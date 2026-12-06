"""CHARIOT: the contract every agent step runs under, enforced by the harness (app/harness/loop.py).

  C  Context          - each step receives a ContextPack (case state + memory) and its digest is traced.
  H  Honesty          - verdicts carry confidence; low confidence is never committed; generated text is
                        checked against case facts (no invented ARNs, amounts, rule IDs or Aadhaar numbers).
  A  Authority        - default-deny manifest of which agent may run which action; writes need the Guardian.
  R  Recovery         - L1 retry with feedback + backoff, optional fallback, L2 escalate, L3 human.
  I  Interpretability - every attempt records why it passed/failed; the final rationale is human-readable.
  O  Outcome          - each step ends in exactly one Level and is counted per agent/action.
  T  Traceability     - trace/step ids (nested via contextvars), OTel spans, hash-chained audit, episodes.
"""
from __future__ import annotations

import contextvars
import re
import secrets
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from app.security.masking import _AADHAAR_RE, verhoeff_valid

# ---------------------------------------------------------------- A: Authority
# Default deny: an agent may only run the actions listed here. Actions in WRITE_ACTIONS change the outside
# world (portal filing) and are only reachable through the Guardian's read-back + undo window.
AUTHORITY: dict[str, frozenset[str]] = {
    "agent:intake": frozenset({"extract_case_entities"}),
    "agent:documents": frozenset({"verify_documents", "draft_affidavit"}),
    "agent:eligibility": frozenset({"explain_decision"}),  # the rule engine decides; this agent only explains
    "agent:tracking": frozenset({"track_status", "track_due_cases", "send_whatsapp", "draft_grievance"}),
    "agent:portal": frozenset({"submit_application", "portal_heal", "save_portal_draft"}),
    "agent:concierge": frozenset({"record_consent", "extract_case_entities", "update_case_facts",
                                  "check_eligibility", "verify_documents", "read_back", "confirm_read_back",
                                  "get_case_status"}),
    # ADK mesh (officer-facing, read-only on cases)
    "vakriti_case_supervisor": frozenset({"query_cases", "case_timeline", "eligibility_agent", "grievance_agent"}),
    "eligibility_agent": frozenset({"check_rules", "list_schemes"}),
    "grievance_agent": frozenset({"case_timeline"}),
    # Vakriti 2.0 assistant (app/assistant/tools.py): the tools each signed-in role's assistant may call.
    # Writes still go through the Guardian (propose -> confirm -> undo window -> commit).
    "role:citizen": frozenset({"list_schemes", "scheme_info", "start_application", "set_facts", "check_eligibility",
                               "documents_needed", "propose_draft", "confirm_proposal", "get_case_status",
                               "flag_fraud_intent"}),
    "role:csc_operator": frozenset({"list_schemes", "scheme_info", "start_application", "set_facts",
                                    "check_eligibility", "documents_needed", "propose_draft", "confirm_proposal",
                                    "get_case_status", "flag_fraud_intent"}),
    "role:district_officer": frozenset({"list_schemes", "scheme_info", "get_case_status", "flag_fraud_intent"}),
    "role:platform_admin": frozenset({"list_schemes", "scheme_info", "get_case_status", "flag_fraud_intent"}),
}
WRITE_ACTIONS = frozenset({"submit_application", "save_portal_draft"})


class AuthorityDenied(PermissionError):
    def __init__(self, agent: str, action: str, why: str):
        super().__init__(f"{agent} may not run {action}: {why}")
        self.agent, self.action, self.why = agent, action, why


def check_authority(agent: str, action: str, via_guardian: bool = False) -> str:
    """Return a short grant reason, or raise AuthorityDenied."""
    allowed = AUTHORITY.get(agent)
    if allowed is None:
        raise AuthorityDenied(agent, action, "agent is not in the authority manifest")
    if action not in allowed:
        raise AuthorityDenied(agent, action, "action not granted to this agent")
    if action in WRITE_ACTIONS and not via_guardian:
        raise AuthorityDenied(agent, action, "write actions must go through the Guardian")
    return "granted" + (" via guardian" if via_guardian else "")


# ---------------------------------------------------------------- H: Honesty
_ARN_RE = re.compile(r"\b[A-Z]{2,6}(?:-[A-Z]{2,6})*-\d{4}-\d{3,8}\b")  # e.g. TN-CMC-2026-48213
_RULE_RE = re.compile(r"\bR-\d{3}\b")
_AMOUNT_RE = re.compile(r"(?:Rs\.?|₹|INR)\s*([\d,]+)")


def grounding_problems(text: str, *, facts: dict[str, Any] | None = None, arn: str | None = None,
                       rule_ids: list[str] | None = None, require: list[str] | None = None) -> list[str]:
    """Claims in generated text that the case does not support. Empty list = grounded."""
    facts = facts or {}
    problems: list[str] = []
    for m in _AADHAAR_RE.finditer(text):
        if verhoeff_valid("".join(m.groups())):
            problems.append("contains an Aadhaar number")
    for found in set(_ARN_RE.findall(text)):
        if found != arn:
            problems.append(f"mentions ARN {found} which is not this case's ARN")
    if rule_ids is not None:
        for rid in set(_RULE_RE.findall(text)) - set(rule_ids):
            problems.append(f"cites rule {rid} which is not in the decision")
    known_amounts = {int(v) for v in facts.values() if isinstance(v, int | float) and not isinstance(v, bool)}
    for raw in _AMOUNT_RE.findall(text):
        digits = raw.replace(",", "")
        if digits.isdigit() and known_amounts and int(digits) not in known_amounts:
            problems.append(f"states amount Rs {raw} which is not in the case facts")
    for needed in require or []:
        if needed and needed not in text:
            problems.append(f"omits required detail {needed!r}")
    return problems


# ---------------------------------------------------------------- I + T: Trace records
_current: contextvars.ContextVar[StepTrace | None] = contextvars.ContextVar("vakriti_step", default=None)


def _id(n: int = 8) -> str:
    return secrets.token_hex(n)


@dataclass
class Attempt:
    n: int
    ok: bool
    reason: str
    confidence: float
    ms: float
    error: str | None = None


@dataclass
class StepTrace:
    agent: str
    action: str
    case_id: str
    trace_id: str = field(default_factory=lambda: _id(8))
    step_id: str = field(default_factory=lambda: _id(4))
    parent_id: str | None = None
    authority: str = ""
    context_digest: str = ""
    context_keys: list[str] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)
    recovery: list[str] = field(default_factory=list)  # e.g. backoff 0.4s, fallback used, escalated
    level: str = ""
    rationale: str = ""
    started: float = field(default_factory=time.time)
    ended: float | None = None

    @classmethod
    def start(cls, agent: str, action: str, case_id: str) -> tuple[StepTrace, contextvars.Token[StepTrace | None]]:
        parent = _current.get()
        t = cls(agent, action, case_id)
        if parent is not None:  # nested step: same trace, linked to its parent
            t.trace_id, t.parent_id = parent.trace_id, parent.step_id
        return t, _current.set(t)

    def finish(self, token: contextvars.Token[StepTrace | None], level: str, rationale: str) -> None:
        self.level, self.rationale, self.ended = level, rationale, time.time()
        _current.reset(token)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["duration_ms"] = round(((self.ended or time.time()) - self.started) * 1000, 1)
        return d


def current_step() -> StepTrace | None:
    return _current.get()


# ---------------------------------------------------------------- O: Outcome accounting
class OutcomeLedger:
    """In-process counts per agent/action. Durable history lives in episodic memory and the audit log."""

    def __init__(self) -> None:
        self._counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._attempts: dict[str, int] = defaultdict(int)

    def record(self, agent: str, action: str, level: str, attempts: int) -> None:
        key = f"{agent}/{action}"
        self._counts[key][level] += 1
        self._attempts[key] += attempts

    def summary(self) -> dict[str, dict[str, Any]]:
        out = {}
        for key, counts in self._counts.items():
            total = sum(counts.values())
            out[key] = {**counts, "total": total, "commit_rate": round(counts.get("commit", 0) / total, 3),
                        "avg_attempts": round(self._attempts[key] / total, 2)}
        return out


ledger = OutcomeLedger()
