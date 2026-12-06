"""Deterministic, versioned eligibility rule engine.

Gemini never decides eligibility. It extracts facts; this engine evaluates them
against versioned YAML rules and returns a decision citing rule IDs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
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
    # Vakriti 2.0 scheme format (empty for the prototype YAML files)
    kind: str = ""
    display_names: dict[str, str] = field(default_factory=dict, hash=False, compare=False)
    fields: tuple[dict[str, Any], ...] = ()
    readback: tuple[str, ...] = ()
    documents: tuple[dict[str, Any], ...] = ()
    portal: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)
    intake_hints: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)
    fee: int = 0
    body: dict[str, Any] = field(default_factory=dict, hash=False, compare=False, repr=False)

    def get_field(self, key: str) -> dict[str, Any] | None:
        return next((f for f in self.fields if f["key"] == key), None)

    def label(self, key: str, language: str = "en") -> str:
        f = self.get_field(key) or next((d for d in self.documents if d.get("type") == key), None)
        labels = (f or {}).get("label") or {}
        return labels.get(language) or labels.get("en") or key.replace("_", " ")

    def name(self, language: str = "en") -> str:
        return self.display_names.get(language) or self.display_names.get("en") or self.display_name

    @property
    def rule_fields(self) -> list[str]:
        out: list[str] = []
        for r in self.rules:
            for k in (r.get("field"), r.get("key_field")):
                if k and k not in out:
                    out.append(k)
        return out


def scheme_from_dict(raw: dict[str, Any]) -> Scheme:
    """Both formats: the prototype YAML (display_name str, required_documents) and the 2.0 YAML
    (display_name {en,ta,hi}, fields, documents, portal, intake_hints)."""
    names = raw["display_name"] if isinstance(raw["display_name"], dict) else {"en": raw["display_name"]}
    documents = tuple(raw.get("documents") or ())
    required_docs = raw.get("required_documents") or [d["type"] for d in documents if d.get("required", True)]
    return Scheme(
        code=raw["scheme"],
        version=raw["version"],
        display_name=names.get("en", raw["scheme"]),
        state=raw.get("state", ""),
        coverage=int(raw.get("coverage_per_family_per_year") or 0),
        required_documents=tuple(required_docs),
        rules=tuple(raw["rules"]),
        lists=raw.get("lists", {}),
        maps=raw.get("maps", {}),
        kind=raw.get("kind", ""),
        display_names=names,
        fields=tuple(raw.get("fields") or ()),
        readback=tuple(raw.get("readback") or ()),
        documents=documents,
        portal=raw.get("portal") or {},
        intake_hints=raw.get("intake_hints") or {},
        fee=int((raw.get("fee") or {}).get("amount", 0) if isinstance(raw.get("fee"), dict) else raw.get("fee") or 0),
        body=raw,
    )


def load_scheme_file(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text())


@lru_cache
def load_schemes() -> dict[str, Scheme]:
    """Every scheme YAML in app/rules/schemes (prototype + 2.0). User-facing 2.0 flows go through
    app.rules.registry (DB-backed, versioned, public schemes only)."""
    schemes: dict[str, Scheme] = {}
    for path in sorted(SCHEME_DIR.glob("*.yaml")):
        raw = load_scheme_file(path)
        schemes[raw["scheme"]] = scheme_from_dict(raw)
    return schemes


def parse_date(value: Any) -> date | None:
    """YYYY-MM-DD (portal format), DD/MM/YYYY or DD-MM-YYYY."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    m = re.fullmatch(r"(\d{4})", text)  # a bare year of birth: assume 1 July
    return date(int(m.group(1)), 7, 1) if m else None


def age_on(dob: date, today: date | None = None) -> int:
    today = today or date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def _norm(value: Any) -> str:
    return " ".join(str(value).lower().split())


def _evaluate_rule(rule: dict[str, Any], facts: dict[str, Any], scheme: Scheme) -> RuleResult:
    rid, text, op = rule["id"], rule["text"], rule["op"]
    value = facts.get(rule["field"])
    if op == "not_present":  # e.g. "must not already hold X": absence passes
        ok = value in (None, "") or _norm(value) in {"no", "none", "false", "0"}
        return RuleResult(rid, text, ok, "" if ok else f"{rule['field']} is present: {value!r}")
    if value in (None, ""):  # not stated yet is "needs info", never "ineligible" (that includes `present`)
        return RuleResult(rid, text, None, f"missing fact: {rule['field']}")

    match op:
        case "gte":
            ok = float(value) >= float(rule["value"])
            return RuleResult(rid, text, ok, f"{value} >= {rule['value']}")
        case "between":
            lo, hi = float(rule["min"]), float(rule["max"])
            ok = lo <= float(value) <= hi
            return RuleResult(rid, text, ok, f"{rule['min']} <= {value} <= {rule['max']}")
        case "age_gte":
            dob = parse_date(value)
            if dob is None:
                return RuleResult(rid, text, None, f"missing fact: {rule['field']}")  # unreadable date: ask again
            as_of = parse_date(facts["as_of"]) if facts.get("as_of") else None
            age = age_on(dob, as_of)
            ok = age >= int(rule["value"])
            return RuleResult(rid, text, ok, f"age {age} vs required {rule['value']}")
        case "present":
            return RuleResult(rid, text, True, "")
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


def evaluate(scheme_code: str, facts: dict[str, Any], documents: set[str] | None = None,
             scheme: Scheme | None = None) -> Decision:
    """`scheme` pins an exact version (cases keep the version they started with); default = YAML on disk."""
    scheme = scheme or load_schemes()[scheme_code]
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


def suggest_schemes(facts: dict[str, Any], codes: list[str] | None = None) -> list[Decision]:
    """Evaluate every scheme (or only `codes`) and rank: eligible first, then needs-info, then ineligible."""
    order = {Outcome.ELIGIBLE: 0, Outcome.NEEDS_INFO: 1, Outcome.INELIGIBLE: 2}
    decisions = [evaluate(code, facts) for code in load_schemes() if codes is None or code in codes]
    return sorted(decisions, key=lambda d: (order[d.outcome], len(d.failed_rules)))
