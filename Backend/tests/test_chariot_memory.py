"""CHARIOT harness, the outer loop, agent memory and the Secret Manager layer."""
import asyncio
from types import SimpleNamespace

import pytest

from app.agents import adk_app
from app.harness import loop as harness
from app.harness.chariot import AuthorityDenied, check_authority, grounding_problems
from app.harness.context import build_context
from app.harness.loop import Level, Verdict, run_loop, run_step
from app.memory.seed import seed_semantic
from app.memory.store import MemoryStore
from app.security.masking import verhoeff_valid
from app.security.secrets import SecretStore, SecretUnavailable, audit_env_file


@pytest.fixture
async def bound(repo):
    """Harness bound to a real repo + memory (as main.py does), unbound afterwards."""
    memory = MemoryStore(repo)
    harness.bind(repo, memory, backoff=0.01)
    yield repo, memory
    harness.bind(None, None, backoff=0.2)


def _aadhaar() -> str:
    base = "23456789012"
    return next(base + d for d in "0123456789" if verhoeff_valid(base + d))


async def _ok(attempt, feedback):
    return "value"


# ---------------------------------------------------------------- A: authority
async def test_unauthorised_agent_is_denied_and_nothing_runs():
    ran = []

    async def act(attempt, feedback):
        ran.append(attempt)
        return 1

    out = await run_step("submit_application", "C1", act, lambda v: Verdict(True), agent="agent:intake")
    assert out.level == Level.DENIED and ran == [] and "may not run" in out.reasons[0]


def test_writes_require_the_guardian():
    with pytest.raises(AuthorityDenied, match="Guardian"):
        check_authority("agent:portal", "submit_application")
    assert check_authority("agent:portal", "submit_application", via_guardian=True) == "granted via guardian"
    with pytest.raises(AuthorityDenied, match="manifest"):
        check_authority("agent:rogue", "query_cases")


def test_adk_tool_outside_authority_is_blocked():
    tool = SimpleNamespace(name="query_cases")
    ctx = SimpleNamespace(agent_name="grievance_agent", state={})
    blocked = adk_app._authority_callback(tool, {}, ctx)
    assert blocked and "may not run" in blocked["error"]
    allowed = adk_app._authority_callback(SimpleNamespace(name="case_timeline"), {}, ctx)
    assert allowed is None


# ---------------------------------------------------------------- H: honesty
async def test_low_confidence_is_never_committed():
    out = await run_step("extract_case_entities", "C1", _ok, lambda v: Verdict(True, "parsed", 0.4),
                         max_retries=2, agent="agent:intake")
    assert out.level == Level.L2_ESCALATE
    assert "not committing a guess" in out.trace.attempts[0].reason


def test_grounding_catches_invented_claims():
    facts = {"claim_amount": 120000}
    assert grounding_problems("ARN TN-CMC-2026-11111, Rs 1,20,000, rule R-114", facts=facts,
                              arn="TN-CMC-2026-11111", rule_ids=["R-114"]) == []
    problems = grounding_problems(f"ARN TN-CMC-2026-99999 approved Rs 2,00,000 per R-999, Aadhaar {_aadhaar()}",
                                  facts=facts, arn="TN-CMC-2026-11111", rule_ids=["R-114"])
    assert {p.split(" ")[0] for p in problems} == {"mentions", "states", "cites", "contains"}


# ---------------------------------------------------------------- R: recovery
async def test_fallback_after_budget_is_marked_degraded(bound):
    async def boom(attempt, feedback):
        raise TimeoutError("model timeout")

    async def template(reasons):
        return "template text"

    out = await run_step("explain_decision", "C1", boom, lambda v: Verdict(True), max_retries=2,
                         agent="agent:eligibility", fallback=template)
    assert out.level == Level.COMMIT and out.degraded and out.value == "template text"
    assert out.trace.recovery[0].startswith("backoff") and "fallback used" in out.trace.recovery
    episode = (await bound[1].episodes(action="explain_decision"))[0]
    assert episode["outcome"] == "degraded"  # counts as a lesson, not a success


# ---------------------------------------------------------------- I + T: interpretability, traceability
async def test_trace_is_persisted_to_audit_chain_and_episodes(bound):
    repo, memory = bound
    case = await repo.create_case()
    outer_ids = {}

    async def act(attempt, feedback):
        inner = await run_step("explain_decision", case.id, _ok, lambda v: Verdict(True, "inner ok"),
                               agent="agent:eligibility")
        outer_ids["inner"] = inner.trace
        return attempt

    out = await run_step("extract_case_entities", case.id, act, lambda v: Verdict(v >= 2, "need a second pass"),
                         agent="agent:intake")
    assert out.level == Level.COMMIT and out.attempts == 2
    assert outer_ids["inner"].trace_id == out.trace.trace_id  # nested step shares the trace
    assert outer_ids["inner"].parent_id == out.trace.step_id

    steps = [e.payload for e in await repo.events(case.id) if e.kind == "harness_step"]
    outer = next(s for s in steps if s["action"] == "extract_case_entities")
    assert [a["reason"] for a in outer["attempts"]] == ["need a second pass", "need a second pass"]
    assert outer["authority"] == "granted" and outer["level"] == "commit"
    assert await repo.verify_chain(case.id)
    assert {e["action"] for e in await memory.episodes(case_id=case.id)} == {"extract_case_entities",
                                                                             "explain_decision"}


# ---------------------------------------------------------------- memory
async def test_semantic_memory_recall_and_confidence(repo):
    memory = MemoryStore(repo)
    assert await seed_semantic(memory) > 10
    hits = await memory.recall("latcham rupees", ["glossary"])
    assert hits and hits[0]["key"] == "latcham"
    await memory.remember("lesson", "x", {"v": 1}, confidence=0.9)
    await memory.remember("lesson", "x", {"v": 2}, confidence=0.5)  # weaker claim does not overwrite
    assert await memory.fact("lesson", "x") == {"v": 1}


async def test_procedural_memory_forgets_what_stops_working(repo):
    memory = MemoryStore(repo)
    steps = {"selector": '[id="pname"]'}
    await memory.learn("portal_locate", "beneficiary_name", steps, success=True)
    assert (await memory.procedure("portal_locate", "beneficiary_name"))["steps"] == steps
    await memory.learn("portal_locate", "beneficiary_name", steps, success=False)
    assert await memory.procedure("portal_locate", "beneficiary_name") is None  # 1 win, 1 loss: not trusted


async def test_context_pack_carries_lessons_and_masks_pii(repo):
    memory = MemoryStore(repo)
    await seed_semantic(memory)
    case = await repo.create_case()
    await repo.update_case(case.id, facts={"phone": "9876543210", "package": "Cardiac CABG"}, scheme="CMCHIS")
    await memory.record_episode("agent:intake", "extract_case_entities", "human",
                                "ration card misheard twice; ask digit by digit", case_id="C-OTHER")
    pack = await build_context(memory, "agent:intake", "extract_case_entities", await repo.get_case(case.id))
    text = pack.render(6000)
    assert "ask digit by digit" in text  # episodic lesson from another case
    assert "Cardiac CABG" in text and "9876543210" not in text  # semantic knowledge in, PII masked
    assert "extract_case_entities" in text.split("\n")[1]  # authority section first
    assert len(pack.render(200)) <= 200 and pack.digest() == pack.digest()


# ---------------------------------------------------------------- looping
async def test_loop_stops_when_done_on_budget_and_without_progress():
    todo = [3, 2, 1]

    async def observe():
        return list(todo)

    async def pop(state, i):
        todo.pop()

    done = await run_loop("track_due_cases", "loop", agent="agent:tracking", observe=observe,
                          done=lambda s: not s, step=pop, fingerprint=tuple)
    assert done.stopped == "done" and done.iterations == 3

    async def stuck(state, i):
        return None

    todo[:] = [1]
    spin = await run_loop("track_due_cases", "loop", agent="agent:tracking", observe=observe,
                          done=lambda s: not s, step=stuck, fingerprint=tuple)
    assert spin.stopped == "no_progress" and spin.iterations == 1

    async def slow(state, i):
        await asyncio.sleep(0.02)

    counter = iter(range(1000))

    async def changing():
        return next(counter)

    timed = await run_loop("track_due_cases", "loop", agent="agent:tracking", observe=changing,
                           done=lambda s: False, step=slow, deadline_s=0.05, max_iterations=100)
    assert timed.stopped == "deadline"
    capped = await run_loop("track_due_cases", "loop", agent="agent:tracking", observe=changing,
                            done=lambda s: False, step=stuck, max_iterations=4)
    assert capped.stopped == "budget" and capped.iterations == 4
    denied = await run_loop("submit_application", "loop", agent="agent:tracking", observe=observe,
                            done=lambda s: False, step=stuck)
    assert denied.stopped == "denied"


# ---------------------------------------------------------------- secrets (key vault)
def test_secret_store_backends(monkeypatch, tmp_path):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    assert SecretStore("env", "").require("gemini_api_key") == "test-key"
    monkeypatch.delenv("VAKRITI_WHATSAPP_TOKEN", raising=False)
    with pytest.raises(SecretUnavailable):
        SecretStore("env", "").require("whatsapp_token")
    with pytest.raises(SecretUnavailable, match="VAKRITI_GCP_PROJECT"):
        SecretStore("gcp", "")
    env = tmp_path / ".env"
    env.write_text("VAKRITI_GCP_PROJECT=p\nGOOGLE_API_KEY=AIzaFAKE\n# GOOGLE_API_KEY=old\nVAKRITI_WHATSAPP_TOKEN=\n"
                   "VAKRITI_DATABASE_URL=sqlite+aiosqlite:///./v.db\n")
    assert audit_env_file(env) == ["GOOGLE_API_KEY"]
    env.write_text("VAKRITI_DATABASE_URL=postgresql+asyncpg://u:pw@/db\n")
    assert audit_env_file(env) == ["VAKRITI_DATABASE_URL"]


# ---------------------------------------------------------------- semantic recall with embeddings
_TOPICS = {"kidney": [1.0, 0.0, 0.0], "renal": [1.0, 0.0, 0.0], "eye": [0.0, 1.0, 0.0], "cataract": [0.0, 1.0, 0.0]}


async def test_semantic_recall_uses_embeddings_for_paraphrase(repo, monkeypatch):
    calls: list[list[str]] = []

    async def fake_embed(texts, task="RETRIEVAL_DOCUMENT"):
        calls.append(texts)
        out = []
        for t in texts:
            vec = next((v for word, v in _TOPICS.items() if word in t.lower()), [0.0, 0.0, 1.0])
            out.append(list(vec))
        return out

    from app import gemini
    monkeypatch.setattr(gemini, "embed", fake_embed)
    memory = MemoryStore(repo)
    await memory.remember("package", "renal_transplant", {"rate": 300000}, text="renal transplant surgery package")
    await memory.remember("package", "cataract", {"rate": 15000}, text="cataract surgery package")
    hits = await memory.recall("kidney maathu operation")  # no shared keyword with the renal fact
    assert hits and hits[0]["key"] == "renal_transplant"
    assert all(h["key"] != "cataract" for h in hits)  # below the similarity floor, no keyword overlap

    n = len(calls)
    await memory.remember("package", "cataract", {"rate": 16000}, text="cataract surgery package")
    assert len(calls) == n  # unchanged text: the stored embedding is reused


async def test_recall_falls_back_to_keywords_when_embeddings_fail(repo, monkeypatch):
    async def no_embed(texts, task="RETRIEVAL_DOCUMENT"):
        return None

    from app import gemini
    monkeypatch.setattr(gemini, "embed", no_embed)
    memory = MemoryStore(repo)
    await memory.remember("glossary", "latcham", {"normalise_to": "100000"}, text="latcham Tamil one lakh")
    assert (await memory.recall("latcham"))[0]["key"] == "latcham"


# ---------------------------------------------------------------- lessons backend (Memory Bank in GCP)
class _FakeLessons:
    def __init__(self):
        self.added: list[tuple[str, str]] = []

    async def add(self, fact, topic):
        self.added.append((fact, topic))

    async def search(self, query, k):
        from app.memory.base import Fact
        return [(0.9, Fact("lesson", "m1", {"fact": f}, f, "memory_bank", 1.0, True)) for f, _ in self.added][:k]


async def test_failed_episodes_become_lessons_and_are_recalled(repo):
    lessons = _FakeLessons()
    memory = MemoryStore(repo, lessons=lessons)
    await memory.record_episode("agent:portal", "submit_claim", "commit", "ok")
    await memory.record_episode("agent:portal", "submit_claim", "escalate", "OTP field not found on Aadhaar 2341 2341 2346")
    await asyncio.sleep(0)  # the lesson write runs as a background task
    await asyncio.sleep(0)
    assert len(lessons.added) == 1 and lessons.added[0][1] == "submit_claim"
    assert "2341 2341 2346" not in lessons.added[0][0]  # masked before it leaves the process
    await memory.remember("lesson", "otp", {"v": 1}, text="ask the operator for the OTP early")
    hits = await memory.recall("OTP field", ["lesson"])
    assert hits and all(h["namespace"] == "lesson" for h in hits)
    assert await memory.fact("lesson", "otp") is None  # lessons are not stored as keyed facts in Memory Bank


# ---------------------------------------------------------------- BigQuery export
class _FakeJob:
    def __init__(self, rows=None):
        self._rows = rows or []

    def result(self):
        return self._rows


class _FakeBigQuery:
    project = "demo"

    def __init__(self):
        self.tables: dict[str, list[dict]] = {}

    def create_table(self, table, exists_ok=False):
        self.tables.setdefault(f"{table.project}.{table.dataset_id}.{table.table_id}", [])

    def query(self, sql):
        from datetime import datetime
        table_id = sql.split("`")[1]
        col = sql.split("MAX(")[1].split(")")[0]
        vals = [r[col] for r in self.tables[table_id]]
        if col == "ts":
            vals = [datetime.fromisoformat(v) for v in vals]
        return _FakeJob([{"w": max(vals) if vals else None}])

    def load_table_from_json(self, rows, table_id, job_config=None):
        self.tables[table_id].extend(rows)
        return _FakeJob()


async def test_bigquery_export_is_incremental(repo):
    from app.store.analytics import BigQueryExporter

    memory = MemoryStore(repo)
    case = await repo.create_case()
    await memory.record_episode("intake", "extract", "commit", "ok", case_id=case.id)
    bq = _FakeBigQuery()
    exporter = BigQueryExporter(repo, memory, "demo", "vakriti", client=bq)
    assert await exporter.export() == {"audit_events": 1, "memory_episodic": 1}
    row = bq.tables["demo.vakriti.audit_events"][0]
    assert row["case_id"] == case.id and isinstance(row["payload"], str) and "T" in row["ts"]

    await memory.record_episode("portal", "submit", "escalate", "timeout", case_id=case.id)
    assert await exporter.export() == {"audit_events": 0, "memory_episodic": 1}  # only the new row


# ---------------------------------------------------------------- GCP semantic backend (fakes, real request types)
class _Snap:
    def __init__(self, id_, data):
        self.id, self._data = id_, data
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data)


class _Ref:
    def __init__(self, store, id_):
        self.store, self.id = store, id_

    async def get(self, transaction=None):
        return _Snap(self.id, self.store.get(self.id))

    async def set(self, data):
        self.store[self.id] = data


class _Col:
    def __init__(self, store):
        self.store = store

    def document(self, id_):
        return _Ref(self.store, id_)


class _FakeFirestore:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def collection(self, name):
        return _Col(self.docs)

    async def get_all(self, refs):
        for r in refs:
            yield await r.get()


async def test_vector_search_semantic_upserts_and_reranks():
    from google.cloud import aiplatform_v1

    from app.config import Settings
    from app.memory.gcp import VectorSearchSemantic, doc_id

    upserts, queries = [], []

    class Index:
        async def upsert_datapoints(self, request):
            assert isinstance(request, aiplatform_v1.UpsertDatapointsRequest)
            upserts.append(request)

    class Match:
        async def find_neighbors(self, request):
            queries.append(request)
            n = aiplatform_v1.FindNeighborsResponse.Neighbor(
                datapoint=aiplatform_v1.IndexDatapoint(datapoint_id=doc_id("package", "CMCHIS:Renal")), distance=0.8)
            return aiplatform_v1.FindNeighborsResponse(
                nearest_neighbors=[aiplatform_v1.FindNeighborsResponse.NearestNeighbors(neighbors=[n])])

    s = Settings(memory_backend="gcp", vector_index="projects/p/locations/l/indexes/1",
                 vector_endpoint="projects/p/locations/l/indexEndpoints/2")
    fs = _FakeFirestore()
    sem = VectorSearchSemantic(s, client=fs, index_client=Index(), match_client=Match())
    memory = MemoryStore(None, s, semantic=sem, episodic=object(), procedural=object())  # type: ignore[arg-type]

    from app import gemini

    async def fake_embed(texts, task="RETRIEVAL_DOCUMENT"):
        return [[3.0, 4.0] for _ in texts]

    orig = gemini.embed
    gemini.embed = fake_embed
    try:
        await memory.remember("package", "CMCHIS:Renal", {"rate": 300000}, text="renal transplant package")
        dp = upserts[0].datapoints[0]
        assert dp.datapoint_id == "package::CMCHIS:Renal" and abs(dp.feature_vector[0] - 0.6) < 1e-6  # unit length
        assert dp.restricts[0].allow_list == ["package"]
        await memory.remember("package", "CMCHIS:Renal", {"rate": 310000}, text="renal transplant package")
        assert len(upserts) == 1  # unchanged text: no new embedding or upsert

        hits = await memory.recall("kidney operation", ["package"])
        assert hits[0]["key"] == "CMCHIS:Renal" and hits[0]["value"] == {"rate": 310000}
        assert queries[0].queries[0].datapoint.restricts[0].allow_list == ["package"]
    finally:
        gemini.embed = orig
