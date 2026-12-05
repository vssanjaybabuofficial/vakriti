"""Eligibility agent: the rule engine decides; Gemini Pro only explains the decision in the citizen's language."""
from __future__ import annotations

from typing import Any

from app import gemini
from app.config import get_settings
from app.rules.engine import Decision

EXPLAIN_SYSTEM = """You explain a welfare-scheme eligibility decision to a CSC operator and citizen.
You MUST NOT change the decision. Cite the rule IDs given. Reply in the requested language
(ta = colloquial Tamil in Latin script / Tanglish, hi = Hinglish, en = English), max 2 sentences."""


def template_explanation(d: Decision) -> str:
    if d.outcome.value == "eligible":
        return f"Eligible for {d.scheme} (rules {', '.join(d.cited_rules)} passed)."
    if d.outcome.value == "needs_info":
        return f"Need more details for {d.scheme}: {', '.join(d.missing_facts)}."
    fails = "; ".join(f"{r.rule_id}: {r.text}" for r in d.failed_rules)
    return f"Not eligible for {d.scheme}: {fails}"


async def explain(d: Decision, language: str) -> str:
    try:
        return (await gemini.text(get_settings().pro_model, f"Language: {language}\nDecision: {d.to_dict()}",
                                  system=EXPLAIN_SYSTEM, temperature=0.2)).strip() or template_explanation(d)
    except Exception:  # noqa: BLE001 - explanation is optional; the decision stands
        return template_explanation(d)


def summarize(decisions: list[Decision]) -> dict[str, Any]:
    return {"options": [d.to_dict() for d in decisions]}
