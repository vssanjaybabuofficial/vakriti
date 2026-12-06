"""ADK agent mesh. `root_agent` is the Case Supervisor as registered on Vertex AI Agent Engine /
Gemini Enterprise, where district officers query and act on cases in plain language.

The low-latency voice path calls Supervisor methods directly from the Live bridge; this ADK mesh
serves reasoning-heavy, non-real-time work (officer queries, re-planning, drafting).

CHARIOT is applied through ADK callbacks on every agent in the mesh:
  before_model  - C: appends relevant semantic memory and recent lessons to the request.
  before_tool   - A: default-deny authority check (blocked calls return an error, the tool never runs); T: trace start.
  after_tool    - O/T: outcome recorded as an episode; I: result size and timing.
  on_tool_error - R: the error becomes a structured result with a recovery instruction instead of a crash.

Officer conversations: on Agent Engine, AdkApp stores sessions in the managed VertexAiSessionService and
long-term memories in Vertex AI Memory Bank. The supervisor preloads relevant memories each turn and saves
the session to the Memory Bank after it answers. Locally (adk web) both use ADK's in-memory services; pass
--session_service_uri / --memory_service_uri agentengine://<id> to use the deployed ones."""
from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from google.adk.agents import Agent
from google.adk.tools import AgentTool, preload_memory

from app.config import get_settings
from app.harness.chariot import AuthorityDenied, check_authority, ledger
from app.memory.store import MemoryStore
from app.rules.engine import evaluate, load_schemes
from app.store.repo import Repo

log = logging.getLogger(__name__)
_settings = get_settings()
_repo: Repo | None = None
_memory: MemoryStore | None = None


def bind_repo(repo: Repo, memory: MemoryStore | None = None) -> None:
    global _repo, _memory
    _repo = repo
    _memory = memory or MemoryStore(repo)


# ---------------------------------------------------------------- CHARIOT callbacks
async def _context_callback(callback_context: Any, llm_request: Any) -> None:
    """C: give the model what memory knows that is relevant to the latest user message."""
    if _memory is None:
        return
    query = ""
    for content in reversed(llm_request.contents or []):
        if content.role == "user" and content.parts:
            query = " ".join(p.text for p in content.parts if getattr(p, "text", None))
            if query:
                break
    agent = callback_context.agent_name
    facts = await _memory.recall(query, k=4) if query else []
    lessons = [e["summary"] for e in await _memory.episodes(agent=agent, limit=8) if e["outcome"] != "commit"][:3]
    lines = [f"- [{f['namespace']}] {f['key']}: {f['value']}" for f in facts]
    lines += [f"- avoid: {lesson}" for lesson in lessons]
    if lines:
        llm_request.append_instructions(["Relevant memory (verify with tools before relying on it):\n" + "\n".join(lines)])
    return


def _authority_callback(tool: Any, args: dict[str, Any], tool_context: Any) -> dict[str, Any] | None:
    """A: block tools this agent was not granted. Returning a dict skips the tool call."""
    agent = tool_context.agent_name
    try:
        check_authority(agent, tool.name)
    except AuthorityDenied as denied:
        log.warning("ADK authority denied: %s", denied)
        ledger.record(agent, tool.name, "denied", 0)
        return {"error": str(denied), "instruction": "You are not allowed to do this. Tell the officer who can."}
    tool_context.state[f"temp:t0:{tool.name}"] = time.perf_counter()
    return None


async def _outcome_callback(tool: Any, args: dict[str, Any], tool_context: Any,
                            tool_response: dict[str, Any]) -> dict[str, Any] | None:
    """O + T: count the outcome and store it as an episode tied to this invocation."""
    agent = tool_context.agent_name
    t0 = tool_context.state.get(f"temp:t0:{tool.name}")
    ms = round((time.perf_counter() - t0) * 1000, 1) if t0 else None
    ok = not (isinstance(tool_response, dict) and tool_response.get("error"))
    ledger.record(agent, tool.name, "commit" if ok else "escalate", 1)
    if _memory is not None:
        await _memory.record_episode(agent, tool.name, "commit" if ok else "escalate",
                                     f"{tool.name}({', '.join(sorted(args))}) -> {'ok' if ok else tool_response.get('error')}"
                                     f"{f' in {ms}ms' if ms is not None else ''}",
                                     case_id=args.get("case_id"), trace_id=tool_context.invocation_id or "")
    return None


async def _recovery_callback(tool: Any, args: dict[str, Any], tool_context: Any,
                             error: Exception) -> dict[str, Any] | None:
    """R: a failing tool returns a structured error so the agent can re-plan instead of the run crashing."""
    agent = tool_context.agent_name
    log.warning("ADK tool %s failed for %s: %s", tool.name, agent, error)
    ledger.record(agent, tool.name, "escalate", 1)
    if _memory is not None:
        await _memory.record_episode(agent, tool.name, "escalate", f"{tool.name} raised {type(error).__name__}: {error}",
                                     case_id=args.get("case_id"), trace_id=tool_context.invocation_id or "")
    return {"error": f"{type(error).__name__}: {error}",
            "instruction": "Do not guess the answer. Say the data is unavailable right now, or try a narrower query."}


async def _save_memory_callback(callback_context: Any) -> None:
    """After the supervisor answers, hand the session to Memory Bank, which extracts long-term memories
    (an officer's district, recurring questions). Never fails the turn when no memory service is set up."""
    try:
        await callback_context.add_session_to_memory()
    except Exception as exc:  # noqa: BLE001 - memory is best-effort; the answer is already delivered
        log.info("session not saved to memory: %s", exc)


CHARIOT_CALLBACKS: dict[str, Any] = {
    "before_model_callback": _context_callback,
    "before_tool_callback": _authority_callback,
    "after_tool_callback": _outcome_callback,
    "on_tool_error_callback": _recovery_callback,
}


async def _r() -> Repo:
    """Lazy repo for Agent Engine, where main.py's lifespan does not run."""
    if _repo is None:
        repo = Repo(_settings.database_url_resolved())
        await repo.init()
        bind_repo(repo)
    assert _repo is not None
    return _repo


async def query_cases(scheme: str = "", district: str = "", status: str = "", min_age_days: int = 0) -> dict[str, Any]:
    """Find cases. scheme: DHAS|DEP|DIC; status: e.g. submitted, query_raised, under_review; min_age_days:
    only cases submitted at least this many days ago. Returns count and up to 20 case summaries."""
    repo = await _r()
    now = datetime.now(UTC)
    rows = []
    for c in await repo.list_cases(limit=1000):
        if scheme and c.scheme != scheme.upper():
            continue
        if district and str(c.facts.get("district", "")).lower() != district.lower():
            continue
        if status and status not in {c.status, c.portal_status}:
            continue
        sub = c.submitted_at.replace(tzinfo=UTC) if c.submitted_at and c.submitted_at.tzinfo is None else c.submitted_at
        age = (now - sub).days if sub else 0
        if min_age_days and age < min_age_days:
            continue
        rows.append({"case_id": c.id, "scheme": c.scheme, "district": c.facts.get("district"), "status": c.status,
                     "portal_status": c.portal_status, "arn": c.arn, "age_days": age})
    return {"count": len(rows), "cases": rows[:20]}


async def case_timeline(case_id: str) -> dict[str, Any]:
    """Return the audit timeline (masked) for one case."""
    repo = await _r()
    return {"events": [{"ts": e.ts.isoformat(), "kind": e.kind, "actor": e.actor, "payload": e.payload}
                       for e in await repo.events(case_id)]}


def check_rules(scheme: str, facts: dict[str, Any]) -> dict[str, Any]:
    """Evaluate the deterministic rule engine for a scheme against facts. Always use this; never guess."""
    return evaluate(scheme.upper(), facts).to_dict()


def list_schemes() -> dict[str, Any]:
    """List supported schemes, versions and required documents."""
    return {code: {"version": s.version, "name": s.display_name, "required_documents": list(s.required_documents)}
            for code, s in load_schemes().items()}


eligibility_agent = Agent(
    name="eligibility_agent",
    model=_settings.pro_model,
    description="Explains scheme eligibility using the deterministic rule engine and cites rule IDs.",
    instruction="Use check_rules for every decision. Never override its outcome. Cite rule IDs.",
    tools=[check_rules, list_schemes],
    **CHARIOT_CALLBACKS,
)

grievance_agent = Agent(
    name="grievance_agent",
    model=_settings.flash_model,
    description="Drafts demo grievances for delayed applications, for operator/officer approval.",
    instruction="Draft concise, polite grievances (<150 words). Include ARN, dates, status. Never include Aadhaar.",
    tools=[case_timeline],
    **CHARIOT_CALLBACKS,
)

root_agent = Agent(
    name="vakriti_case_supervisor",
    model=_settings.pro_model,
    description="Vakriti Case Supervisor: tracks CSC welfare applications and answers district officers.",
    instruction="""You help district officers and CSC operators understand welfare applications filed through Vakriti.
Use query_cases for counts and lists ("How many DHAS applications in North District are stuck for more than 30 days?"
-> query_cases(scheme="DHAS", district="North District", min_age_days=30)). Use case_timeline for details.
Delegate eligibility questions to eligibility_agent and grievance drafting to grievance_agent.
Never reveal Aadhaar numbers or OTPs. Be concise; use tables for lists.
If a tool returns an error, say what is unavailable; never fill the gap with a guess.""",
    tools=[query_cases, case_timeline, AgentTool(agent=eligibility_agent), AgentTool(agent=grievance_agent),
           preload_memory],
    after_agent_callback=_save_memory_callback,
    **CHARIOT_CALLBACKS,
)
