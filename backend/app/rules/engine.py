"""Deterministic, versioned eligibility rule engine.

Gemini never decides eligibility. It extracts facts; this engine evaluates them
against versioned YAML rules and returns a decision citing rule IDs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

SCHEME_DIR = Path(__file__).parent / "schemes"


class Outcome(StrEnum):
    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    NEEDS_INFO = "needs_info"


@dataclass(frozen=True)
class RuleResult:
    rule_id: str
    text: str
    passed: bool | None  # None = could not evaluate (missing fact)
    detail: str = ""


@dataclass
class Decision:
    scheme: str
    version: str
    outcome: Outcome
    results: list[RuleResult]
    missing_facts: list[str] = field(default_factory=list)
    missing_documents: list[str] = field(default_factory=list)

    @property
    def failed_rules(self) -> list[RuleResult]:
        return [r for r in self.results if r.passed is False]

    @property
    def cited_rules(self) -> list[str]:
        return [r.rule_id for r in self.results if r.passed is not None]

    def to_dict(self) -> dict[str, Any]:
        return {
            "scheme": self.scheme,
            "version": self.version,
            "outcome": self.outcome.value,
            "cited_rules": self.cited_rules,
            "failed_rules": [{"id": r.rule_id, "text": r.text, "detail": r.detail} for r in self.failed_rules],
            "missing_facts": self.missing_facts,
            "missing_documents": self.missing_documents,
        }


@dataclass(frozen=True)
class Scheme:
    code: str
    version: str
    display_name: str
    state: str
    coverage: int
    required_documents: tuple[str, ...]
    rules: tuple[dict[str, Any], ...]
    lists: dict[str, list[str]]
    maps: dict[str, dict[str, float]]


@lru_cache
def load_schemes() -> dict[str, Scheme]:
    schemes: dict[str, Scheme] = {}
    for path in sorted(SCHEME_DIR.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text())
        schemes[raw["scheme"]] = Scheme(
            code=raw["scheme"],
            version=raw["version"],
            display_name=raw["display_name"],
            state=raw["state"],
            coverage=raw["coverage_per_family_per_year"],
            required_documents=tuple(raw["required_documents"]),
            rules=tuple(raw["rules"]),
            lists=raw.get("lists", {}),
            maps=raw.get("maps", {}),
        )
    return schemes


def _norm(value: Any) -> str:
    return " ".join(str(value).lower().split())


def _evaluate_rule(rule: dict[str, Any], facts: dict[str, Any], scheme: Scheme) -> RuleResult:
    rid, text, op = rule["id"], rule["text"], rule["op"]
    value = facts.get(rule["field"])
    if op != "present" and value in (None, ""):
        return RuleResult(rid, text, None, f"missing fact: {rule['field']}")

    match op:
        case "present":
            ok = value not in (None, "")
            return RuleResult(rid, text, ok, "" if ok else f"{rule['field']} not provided")
        case "eq":
            ok = _norm(value) == _norm(rule["value"])
            return RuleResult(rid, text, ok, f"{value!r} vs required {rule['value']!r}")
        case "lte":
            ok = float(value) <= float(rule["value"])
            return RuleResult(rid, text, ok, f"{value} <= {rule['value']}")
        case "in_list":
            allowed = {_norm(v) for v in scheme.lists[rule["list"]]}
            ok = _norm(value) in allowed
            return RuleResult(rid, text, ok, f"{value!r} {'is' if ok else 'is not'} listed")
        case "in_map":
            keys = {_norm(k) for k in scheme.maps[rule["map"]]}
            ok = _norm(value) in keys
            return RuleResult(rid, text, ok, f"{value!r} {'is' if ok else 'is not'} covered")
        case "lte_map_value":
            key = facts.get(rule["key_field"])
            table = {_norm(k): v for k, v in scheme.maps[rule["map"]].items()}
            limit = table.get(_norm(key)) if key else None
            if limit is None:
                return RuleResult(rid, text, None, f"no rate for {key!r}")
            ok = float(value) <= float(limit)
            return RuleResult(rid, text, ok, f"{value} vs package rate {limit}")
        case "lte_field":
            other = facts.get(rule["other"], scheme.coverage if rule["other"] == "remaining_cover" else None)
            if other is None:
                return RuleResult(rid, text, None, f"missing fact: {rule['other']}")
            ok = float(value) <= float(other)
            return RuleResult(rid, text, ok, f"{value} vs {other}")
        case _:
            raise ValueError(f"unknown rule op {op!r} in {rid}")


def evaluate(scheme_code: str, facts: dict[str, Any], documents: set[str] | None = None) -> Decision:
    scheme = load_schemes()[scheme_code]
    results = [_evaluate_rule(rule, facts, scheme) for rule in scheme.rules]
    missing_facts = [r.detail.removeprefix("missing fact: ") for r in results if r.passed is None]
    documents = documents or set()
    missing_docs = [d for d in scheme.required_documents if d not in documents]

    if any(r.passed is False for r in results):
        outcome = Outcome.INELIGIBLE
    elif missing_facts:
        outcome = Outcome.NEEDS_INFO
    else:
        outcome = Outcome.ELIGIBLE
    return Decision(scheme.code, scheme.version, outcome, results, missing_facts, missing_docs)


def suggest_schemes(facts: dict[str, Any]) -> list[Decision]:
    """Evaluate every scheme and rank: eligible first, then needs-info, then ineligible."""
    order = {Outcome.ELIGIBLE: 0, Outcome.NEEDS_INFO: 1, Outcome.INELIGIBLE: 2}
    decisions = [evaluate(code, facts) for code in load_schemes()]
    return sorted(decisions, key=lambda d: (order[d.outcome], len(d.failed_rules)))
