"""Agent memory: one facade, backends chosen by `VAKRITI_MEMORY_BACKEND`.

semantic   - facts the agents know: scheme rules/documents, package rates, empanelled hospitals, code-mixed
             glossary. Hybrid recall: embedding similarity plus a keyword boost (keyword only when embeddings
             are off or unreachable).
lessons    - what went wrong before, distilled from failed steps; recalled with semantic facts.
episodic   - one row per harness step: which agent did what, the outcome and why. Recalled per case
             (continuity across reconnects) and per agent/action (recent failures to avoid repeating).
procedural - how-to that worked before, with success/failure counts. The portal agent stores healed
             selectors here and tries them first next time; procedures that keep failing are ignored.

             local (dev, tests)        gcp (Cloud Run)
semantic     SQL table + JSON vectors  Firestore docs + Vertex AI Vector Search
lessons      SQL, namespace "lesson"   Vertex AI Memory Bank (Agent Engine)
episodic     SQL table                 Firestore
procedural   SQL table                 Firestore

All writes are PII-masked here, before any backend sees them.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from app import gemini
from app.config import Settings, get_settings
from app.memory.base import EpisodeRow, EpisodicBackend, Fact, LessonBackend, ProceduralBackend, SemanticBackend
from app.security.masking import mask_payload, mask_text
from app.store.repo import Repo

log = logging.getLogger(__name__)
LESSON = "lesson"
_FAILED = {"degraded", "escalate", "human", "denied"}  # degraded: fallback value, a failure for learning


class MemoryStore:
    def __init__(self, repo: Repo, settings: Settings | None = None, *, semantic: SemanticBackend | None = None,
                 episodic: EpisodicBackend | None = None, procedural: ProceduralBackend | None = None,
                 lessons: LessonBackend | None = None) -> None:
        s = settings or get_settings()
        if s.memory_backend == "gcp":
            from app.memory import gcp

            semantic = semantic or gcp.VectorSearchSemantic(s)
            episodic = episodic or gcp.FirestoreEpisodic(s)
            procedural = procedural or gcp.FirestoreProcedural(s)
            if lessons is None and s.agent_engine:
                lessons = gcp.MemoryBankLessons(s)
        else:
            from app.memory import local

            semantic = semantic or local.SqlSemantic(repo)
            episodic = episodic or local.SqlEpisodic(repo)
            procedural = procedural or local.SqlProcedural(repo)
        self.semantic, self.episodic, self.procedural = semantic, episodic, procedural
        self.lessons = lessons  # None: lessons are stored as semantic facts in the "lesson" namespace
        self._tasks: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------------ semantic
    async def remember(self, namespace: str, key: str, value: dict[str, Any], text: str = "",
                       source: str = "agent", confidence: float = 1.0) -> None:
        """Upsert one fact. A lower-confidence write never overwrites a higher-confidence fact."""
        new_text = mask_text(text or key)
        if namespace == LESSON and self.lessons is not None:
            await self.lessons.add(new_text, key)
            return
        cur = await self.semantic.get(namespace, key)
        if cur is not None and cur.confidence > confidence:
            return
        vector = None
        if cur is None or not cur.embedded or cur.text != new_text:  # unchanged facts cost no embedding call
            vectors = await gemini.embed([f"{key} {new_text}"])
            vector = vectors[0] if vectors else None
        embedded = vector is not None or (cur is not None and cur.embedded and cur.text == new_text)
        await self.semantic.put(Fact(namespace, key, mask_payload(value), new_text, source, confidence, embedded),
                                vector)

    async def fact(self, namespace: str, key: str) -> dict[str, Any] | None:
        f = await self.semantic.get(namespace, key)
        return f.value if f else None

    async def recall(self, query: str, namespaces: list[str] | None = None, k: int = 5) -> list[dict[str, Any]]:
        """Facts (and lessons) most relevant to `query`, best first; ties broken by confidence."""
        if not query.strip():
            return []
        vectors = await gemini.embed([query], task="RETRIEVAL_QUERY")
        qvec = vectors[0] if vectors else None
        want_lessons = self.lessons is not None and (namespaces is None or LESSON in namespaces)
        fact_ns = [n for n in namespaces if n != LESSON] if namespaces else None
        jobs = []
        if fact_ns is None or fact_ns:
            jobs.append(self.semantic.search(query, qvec, fact_ns, k))
        if want_lessons:
            jobs.append(self._lessons(query, k))
        scored = [hit for hits in await asyncio.gather(*jobs) for hit in hits]
        scored.sort(key=lambda t: (t[0], t[1].confidence), reverse=True)
        return [f.public() for _, f in scored[:k]]

    async def _lessons(self, query: str, k: int) -> list[tuple[float, Fact]]:
        assert self.lessons is not None
        try:
            return await self.lessons.search(query, k)
        except Exception as exc:  # noqa: BLE001 - lessons are advisory; recall still returns facts
            log.warning("lesson recall failed: %s", exc)
            return []

    # ------------------------------------------------------------------ episodic
    async def record_episode(self, agent: str, action: str, outcome: str, summary: str,
                             case_id: str | None = None, detail: dict[str, Any] | None = None,
                             trace_id: str = "") -> None:
        safe = mask_text(summary)[:2000]
        await self.episodic.add(EpisodeRow(agent, action, outcome, safe, case_id, mask_payload(detail or {}),
                                           trace_id))
        if outcome in _FAILED and self.lessons is not None:  # off the hot path: Memory Bank is a network call
            task = asyncio.create_task(self._add_lesson(f"{agent} / {action} ({outcome}): {safe}", action))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _add_lesson(self, fact: str, topic: str) -> None:
        assert self.lessons is not None
        try:
            await self.lessons.add(fact, topic)
        except Exception as exc:  # noqa: BLE001 - the episode itself is already stored
            log.warning("lesson not stored in Memory Bank: %s", exc)

    async def episodes(self, case_id: str | None = None, agent: str | None = None, action: str | None = None,
                       outcome: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
        return [e.public() for e in await self.episodic.query(case_id, agent, action, outcome, limit)]

    async def episodes_since(self, after: datetime | None, limit: int = 5000) -> list[EpisodeRow]:
        """Oldest first, strictly after `after`: the BigQuery export's incremental read."""
        return await self.episodic.since(after, limit)

    # ------------------------------------------------------------------ procedural
    async def learn(self, skill: str, trigger: str, steps: dict[str, Any], success: bool) -> None:
        """Record that `steps` succeeded/failed for `skill` under `trigger`. Successful steps replace old ones."""
        await self.procedural.learn(skill, trigger, steps, success)

    async def procedure(self, skill: str, trigger: str) -> dict[str, Any] | None:
        """The stored steps, only while they succeed more often than they fail."""
        p = await self.procedural.get(skill, trigger)
        return p if p and p["successes"] > p["failures"] else None

    async def procedures(self, skill: str | None = None) -> list[dict[str, Any]]:
        return await self.procedural.list(skill)
