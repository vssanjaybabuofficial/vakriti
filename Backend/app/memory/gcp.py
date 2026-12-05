"""Google Cloud memory backends.

semantic   - fact documents in Firestore (`memory_semantic`), their vectors in Vertex AI Vector Search
             (streaming index, one restrict per namespace). Recall = nearest neighbours, then the documents
             are fetched from Firestore and re-ranked with a keyword boost.
lessons    - Vertex AI Memory Bank (on the Agent Engine instance): failed steps become memories, and Memory Bank
             consolidates near-duplicates. Recalled by similarity search.
episodic   - Firestore `memory_episodic`, one document per harness step.
procedural - Firestore `memory_procedural`, one document per skill/trigger, updated in a transaction.

Clients are created lazily so importing this module never needs credentials."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from app.config import Settings
from app.memory.base import EpisodeRow, Fact, keyword_scores, tokens, unit
from app.memory.local import apply_outcome

log = logging.getLogger(__name__)
_UNSAFE_ID = re.compile(r"[/\s]+")
LESSON_SCOPE = {"app": "vakriti", "kind": "lesson"}


def doc_id(*parts: str) -> str:
    """Firestore document ids may not contain '/'; keep them readable."""
    return "::".join(_UNSAFE_ID.sub("_", p) for p in parts)[:1500]


class _Firestore:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._settings, self._client = settings, client

    @property
    def db(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.AsyncClient(project=self._settings.gcp_project or None,
                                                 database=self._settings.firestore_database)
        return self._client


class VectorSearchSemantic(_Firestore):
    COLLECTION = "memory_semantic"

    def __init__(self, settings: Settings, client: Any | None = None, index_client: Any | None = None,
                 match_client: Any | None = None) -> None:
        super().__init__(settings, client)
        self._index_client, self._match_client = index_client, match_client

    # -- Vector Search clients (regional; queries go to the endpoint's public domain)
    def _api(self) -> dict[str, Any]:
        return {"api_endpoint": f"{self._settings.vector_location}-aiplatform.googleapis.com"}

    @property
    def index_client(self) -> Any:
        if self._index_client is None:
            from google.cloud import aiplatform_v1

            self._index_client = aiplatform_v1.IndexServiceAsyncClient(client_options=self._api())
        return self._index_client

    async def match_client(self) -> Any:
        if self._match_client is None:
            from google.cloud import aiplatform_v1

            endpoints = aiplatform_v1.IndexEndpointServiceAsyncClient(client_options=self._api())
            ep = await endpoints.get_index_endpoint(name=self._settings.vector_endpoint)
            self._match_client = aiplatform_v1.MatchServiceAsyncClient(
                client_options={"api_endpoint": ep.public_endpoint_domain_name})
        return self._match_client

    # -- documents
    @staticmethod
    def _fact(d: dict[str, Any]) -> Fact:
        return Fact(d["namespace"], d["key"], d.get("value", {}), d.get("text", ""), d.get("source", "agent"),
                    float(d.get("confidence", 1.0)), bool(d.get("embedded", False)))

    async def get(self, namespace: str, key: str) -> Fact | None:
        snap = await self.db.collection(self.COLLECTION).document(doc_id(namespace, key)).get()
        return self._fact(snap.to_dict()) if snap.exists else None

    async def put(self, fact: Fact, vector: list[float] | None) -> None:
        did = doc_id(fact.namespace, fact.key)
        embedded = fact.embedded
        if vector is not None:
            try:
                await self._upsert(did, fact.namespace, vector)
                embedded = True
            except Exception as exc:  # noqa: BLE001 - keep the fact; it is re-embedded on the next seed
                log.warning("vector upsert failed for %s: %s", did, exc)
                embedded = False
        await self.db.collection(self.COLLECTION).document(did).set({
            "namespace": fact.namespace, "key": fact.key, "value": fact.value, "text": fact.text,
            "source": fact.source, "confidence": fact.confidence, "embedded": embedded, "updated_at": _now()})

    async def _upsert(self, did: str, namespace: str, vector: list[float]) -> None:
        from google.cloud import aiplatform_v1

        if not self._settings.vector_index:
            raise RuntimeError("VAKRITI_VECTOR_INDEX is not set")
        dp = aiplatform_v1.IndexDatapoint(
            datapoint_id=did, feature_vector=unit(vector),  # unit length: dot product == cosine
            restricts=[aiplatform_v1.IndexDatapoint.Restriction(namespace="namespace", allow_list=[namespace])])
        await self.index_client.upsert_datapoints(
            request=aiplatform_v1.UpsertDatapointsRequest(index=self._settings.vector_index, datapoints=[dp]))

    async def search(self, query: str, qvec: list[float] | None, namespaces: list[str] | None,
                     k: int) -> list[tuple[float, Fact]]:
        if qvec is not None and self._settings.vector_endpoint:
            try:
                return await self._vector_search(query, qvec, namespaces, k)
            except Exception as exc:  # noqa: BLE001 - e.g. the index is still deploying
                log.warning("vector search unavailable (%s); keyword recall", exc)
        return await self._keyword_search(query, namespaces)

    async def _keyword_search(self, query: str, namespaces: list[str] | None) -> list[tuple[float, Fact]]:
        """Keyword overlap over the (small) curated corpus, for when vectors are unavailable."""
        col = self.db.collection(self.COLLECTION)
        if namespaces:
            from google.cloud.firestore import FieldFilter

            col = col.where(filter=FieldFilter("namespace", "in", namespaces[:30]))
        return keyword_scores(query, [self._fact(s.to_dict()) async for s in col.stream()])

    async def _vector_search(self, query: str, qvec: list[float], namespaces: list[str] | None,
                             k: int) -> list[tuple[float, Fact]]:
        from google.cloud import aiplatform_v1

        restricts = ([aiplatform_v1.IndexDatapoint.Restriction(namespace="namespace", allow_list=namespaces)]
                     if namespaces else [])
        req = aiplatform_v1.FindNeighborsRequest(
            index_endpoint=self._settings.vector_endpoint, deployed_index_id=self._settings.vector_deployed_index_id,
            queries=[aiplatform_v1.FindNeighborsRequest.Query(
                datapoint=aiplatform_v1.IndexDatapoint(feature_vector=unit(qvec), restricts=restricts),
                neighbor_count=k * 4)])
        resp = await (await self.match_client()).find_neighbors(request=req)
        neighbors = list(resp.nearest_neighbors[0].neighbors) if resp.nearest_neighbors else []
        if not neighbors:
            return []
        sims = {n.datapoint.datapoint_id: float(n.distance) for n in neighbors}  # DOT_PRODUCT on unit vectors
        refs = [self.db.collection(self.COLLECTION).document(i) for i in sims]
        q = tokens(query)
        floor = self._settings.memory_min_similarity
        out = []
        async for snap in self.db.get_all(refs):
            if not snap.exists:
                continue
            f = self._fact(snap.to_dict())
            overlap = len(q & tokens(f"{f.key} {f.text}"))
            sim = sims.get(snap.id, 0.0)
            if overlap or sim >= floor:
                out.append((sim + 0.05 * overlap, f))
        return out


class MemoryBankLessons:
    """Lessons from failed steps, kept in Vertex AI Memory Bank on the Agent Engine instance."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._settings, self._client = settings, client

    @property
    def memories(self) -> Any:
        if self._client is None:
            import vertexai

            location = self._settings.agent_engine.split("/locations/")[1].split("/")[0]
            self._client = vertexai.Client(project=self._settings.gcp_project or None, location=location)
        return self._client.aio.agent_engines.memories

    async def add(self, fact: str, topic: str) -> None:
        # generate() with a direct memory lets Memory Bank merge it with similar lessons instead of piling up
        # duplicates. Not awaited to completion: consolidation runs server-side.
        await self.memories.generate(
            name=self._settings.agent_engine, scope=LESSON_SCOPE,
            direct_memories_source={"direct_memories": [{"fact": f"[{topic}] {fact}"}]},
            config={"wait_for_completion": False},
        )

    async def search(self, query: str, k: int) -> list[tuple[float, Fact]]:
        pager = await self.memories.retrieve(name=self._settings.agent_engine, scope=LESSON_SCOPE,
                                             similarity_search_params={"search_query": query, "top_k": k})
        out = []
        async for item in pager:
            m = item.memory
            score = max(0.0, 1.0 - float(item.distance or 0.0))
            out.append((score, Fact("lesson", m.name.rsplit("/", 1)[-1], {"fact": m.fact}, m.fact,
                                    "memory_bank", 1.0, True)))
        return out


class FirestoreEpisodic(_Firestore):
    COLLECTION = "memory_episodic"

    @staticmethod
    def _row(snap: Any) -> EpisodeRow:
        d = snap.to_dict()
        return EpisodeRow(d["agent"], d["action"], d["outcome"], d.get("summary", ""), d.get("case_id"),
                          d.get("detail", {}), d.get("trace_id", ""), d.get("ts"), snap.id)

    async def add(self, ep: EpisodeRow) -> None:
        await self.db.collection(self.COLLECTION).add({
            "case_id": ep.case_id, "agent": ep.agent, "action": ep.action, "outcome": ep.outcome,
            "summary": ep.summary, "detail": ep.detail, "trace_id": ep.trace_id, "ts": ep.ts or _now()})

    async def query(self, case_id: str | None, agent: str | None, action: str | None, outcome: str | None,
                    limit: int) -> list[EpisodeRow]:
        """Equality filters on case_id/agent/action use the composite indexes created by bootstrap.sh;
        `outcome` is filtered here, over a wider window, so it needs no extra indexes."""
        from google.cloud.firestore import FieldFilter, Query

        q = self.db.collection(self.COLLECTION)
        for field_, val in (("case_id", case_id), ("agent", agent), ("action", action)):
            if val is not None:
                q = q.where(filter=FieldFilter(field_, "==", val))
        q = q.order_by("ts", direction=Query.DESCENDING).limit(limit * 4 if outcome else limit)
        rows = [self._row(s) async for s in q.stream()]
        if outcome is not None:
            rows = [r for r in rows if r.outcome == outcome]
        return rows[:limit]

    async def since(self, after: datetime | None, limit: int) -> list[EpisodeRow]:
        from google.cloud.firestore import FieldFilter

        q = self.db.collection(self.COLLECTION)
        if after is not None:
            q = q.where(filter=FieldFilter("ts", ">", after))
        return [self._row(s) async for s in q.order_by("ts").limit(limit).stream()]


class FirestoreProcedural(_Firestore):
    COLLECTION = "memory_procedural"

    async def learn(self, skill: str, trigger: str, steps: dict[str, Any], success: bool) -> None:
        from google.cloud import firestore

        ref = self.db.collection(self.COLLECTION).document(doc_id(skill, trigger))

        @firestore.async_transactional
        async def update(tx: Any) -> None:
            snap = await ref.get(transaction=tx)
            d = snap.to_dict() if snap.exists else {"steps": steps, "successes": 0, "failures": 0}
            cur, ok, bad = apply_outcome(d["steps"], d["successes"], d["failures"], steps, success)
            tx.set(ref, {"skill": skill, "trigger": trigger, "steps": cur, "successes": ok, "failures": bad,
                         "updated_at": _now()})

        await update(self.db.transaction())

    async def get(self, skill: str, trigger: str) -> dict[str, Any] | None:
        snap = await self.db.collection(self.COLLECTION).document(doc_id(skill, trigger)).get()
        if not snap.exists:
            return None
        d = snap.to_dict()
        return {"steps": d["steps"], "successes": d["successes"], "failures": d["failures"]}

    async def list(self, skill: str | None) -> list[dict[str, Any]]:
        from google.cloud.firestore import FieldFilter

        q = self.db.collection(self.COLLECTION)
        if skill:
            q = q.where(filter=FieldFilter("skill", "==", skill))
        rows = [s.to_dict() async for s in q.stream()]
        rows.sort(key=lambda d: (d["skill"], d["trigger"]))
        return [{k: d[k] for k in ("skill", "trigger", "steps", "successes", "failures")} for d in rows]


def _now() -> datetime:
    from app.store.models import utcnow

    return utcnow()
