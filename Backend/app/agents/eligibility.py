"""Eligibility agent: the rule engine decides; Gemini Pro only explains the decision in the citizen's language."""
from __future__ import annotations

from typing import Any

from app import gemini
from app.config import get_settings
from app.harness.chariot import grounding_problems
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


async def explain(d: Decision, language: str, feedback: list[str] | None = None) -> str:
    """Model-written explanation. The harness checks it is grounded and falls back to the template."""
    prompt = f"Language: {language}\nDecision: {d.to_dict()}"
    if feedback:
        prompt += "\nYour previous explanation was rejected: " + "; ".join(feedback) + ". Fix it."
    return (await gemini.text(get_settings().pro_model, prompt, system=EXPLAIN_SYSTEM, temperature=0.2)).strip()


def honesty_check(d: Decision, text: str, facts: dict[str, Any]) -> list[str]:
    """H of CHARIOT: the explanation may only cite rules from the decision and amounts from the case,
    and must not contradict the outcome."""
    problems = grounding_problems(text, facts=facts, rule_ids=[r.rule_id for r in d.results])
    if not text:
        problems.append("empty explanation")
    lowered = text.lower()
    if d.outcome.value == "eligible" and ("not eligible" in lowered or "ineligible" in lowered):
        problems.append("contradicts the decision (says not eligible)")
    return problems


def summarize(decisions: list[Decision]) -> dict[str, Any]:
    return {"options": [d.to_dict() for d in decisions]}
