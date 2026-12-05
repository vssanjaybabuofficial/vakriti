"""ADK agent mesh. `root_agent` is the Case Supervisor as registered on Vertex AI Agent Engine /
Gemini Enterprise, where district officers query and act on cases in plain language.

The low-latency voice path calls Supervisor methods directly from the Live bridge; this ADK mesh
serves reasoning-heavy, non-real-time work (officer queries, re-planning, drafting)."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from google.adk.agents import Agent
from google.adk.tools import AgentTool

from app.config import get_settings
from app.rules.engine import evaluate, load_schemes
from app.store.repo import Repo

_settings = get_settings()
_repo: Repo | None = None


def bind_repo(repo: Repo) -> None:
    global _repo
    _repo = repo


async def _r() -> Repo:
    global _repo
    if _repo is None:
        _repo = Repo(_settings.database_url)
        await _repo.init()
    return _repo


async def query_cases(scheme: str = "", district: str = "", status: str = "", min_age_days: int = 0) -> dict[str, Any]:
    """Find cases. scheme: CMCHIS|PMJAY; status: e.g. submitted, query_raised, under_review; min_age_days:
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
)

grievance_agent = Agent(
    name="grievance_agent",
    model=_settings.flash_model,
    description="Drafts CPGRAMS grievances for delayed applications, for operator/officer approval.",
    instruction="Draft concise, polite grievances (<150 words). Include ARN, dates, status. Never include Aadhaar.",
    tools=[case_timeline],
)

root_agent = Agent(
    name="vakriti_case_supervisor",
    model=_settings.pro_model,
    description="Vakriti Case Supervisor: tracks CSC welfare applications and answers district officers.",
    instruction="""You help district officers and CSC operators understand welfare applications filed through Vakriti.
Use query_cases for counts and lists ("How many CMCHIS claims in Madurai are stuck for more than 30 days?"
-> query_cases(scheme="CMCHIS", district="Madurai", min_age_days=30)). Use case_timeline for details.
Delegate eligibility questions to eligibility_agent and grievance drafting to grievance_agent.
Never reveal Aadhaar numbers or OTPs. Be concise; use tables for lists.""",
    tools=[query_cases, case_timeline, AgentTool(agent=eligibility_agent), AgentTool(agent=grievance_agent)],
)
