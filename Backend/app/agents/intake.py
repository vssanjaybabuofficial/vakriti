"""Intake & Entity agent (Gemini Flash): turns code-mixed utterances into validated case facts."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from app import gemini
from app.config import get_settings

INTAKE_SYSTEM = """You extract welfare-claim facts from a conversation at a Demo State (fictional)
Common Service Centre. Speech is code-mixed Tamil, Tanglish, Hindi, Hinglish or English and was
transcribed by ASR in a noisy room, so expect mis-hearings.
Rules:
- Output only facts the citizen actually stated; never invent values.
- Normalise money to an integer number of rupees ("1.2 lakh", "oru latcham irupathu aayiram",
  "सवा लाख" -> 120000 / 125000).
- When the citizen self-corrects ("Murugan... illa illa, Murugesan"), keep only the corrected value.
- Map procedures to the closest canonical package name if obvious (e.g. "heart operation", "bypass"
  -> "Cardiac CABG"); otherwise give the citizen's words.
- Give a per-field confidence 0-1 reflecting ASR/semantic certainty.
- state is a two-letter code (DS, ...)."""


class FieldValue(BaseModel):
    name: str
    value: str
    confidence: float = Field(ge=0, le=1)


class IntakeResult(BaseModel):
    fields: list[FieldValue]
    language: str = Field(description="dominant language: ta | ta-en | hi | hi-en | en")
    intent: str = Field(description="short description of what the citizen wants")
    scheme_hint: str | None = Field(default=None, description="scheme code, or null")


LEGACY_FIELDS = {
    "beneficiary_name", "applicant_name", "relation", "state", "district", "ration_card_number",
    "ayushman_card_number", "annual_family_income", "hospital", "package", "claim_amount",
    "admission_date", "phone",
}
LEGACY_NUMERIC = {"annual_family_income", "claim_amount"}


def allowed_fields(scheme: Any = None) -> set[str]:
    """Fact keys the intake may set. With a scheme: that scheme's fields (2.0 YAML `fields:`), plus `phone`.
    Without: the prototype fields plus every field of every scheme YAML."""
    from app.rules.engine import load_schemes

    if scheme is not None:
        return {f["key"] for f in scheme.fields} | {"phone"} if scheme.fields else set(LEGACY_FIELDS)
    out = set(LEGACY_FIELDS)
    for sc in load_schemes().values():
        out |= {f["key"] for f in sc.fields}
    return out


def numeric_fields(scheme: Any = None) -> set[str]:
    from app.rules.engine import load_schemes

    schemes = [scheme] if scheme is not None else list(load_schemes().values())
    out = set(LEGACY_NUMERIC) if scheme is None or not scheme.fields else set()
    for sc in schemes:
        out |= {f["key"] for f in sc.fields if f.get("type") == "number"}
    return out


# Computed aliases kept for the prototype code paths and tests.
ALLOWED_FIELDS = allowed_fields()
NUMERIC = numeric_fields()


class FactValidationError(ValueError):
    pass


class ValidatedFact(BaseModel):
    name: str
    value: Any
    confidence: float

    @field_validator("name")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in ALLOWED_FIELDS:
            raise FactValidationError(f"unknown field {v}")
        return v


def validate_facts(result: IntakeResult) -> tuple[dict[str, Any], dict[str, float], list[str]]:
    """JSON-schema-style validation: returns (facts, confidences, problems)."""
    facts: dict[str, Any] = {}
    conf: dict[str, float] = {}
    problems: list[str] = []
    for f in result.fields:
        if f.name not in ALLOWED_FIELDS:
            problems.append(f"unknown field {f.name}")
            continue
        value: Any = f.value.strip()
        if f.name in NUMERIC:
            digits = "".join(ch for ch in value if ch.isdigit() or ch == ".")
            try:
                value = int(float(digits))
            except ValueError:
                problems.append(f"{f.name} is not a number: {f.value!r}")
                continue
        if f.name == "ration_card_number":
            value = "".join(ch for ch in value if ch.isalnum()).upper()
            if not 10 <= len(value) <= 14:
                problems.append(f"ration card number has {len(value)} characters; expected 10-14")
                conf[f.name] = min(f.confidence, 0.3)
        if f.name == "state":
            value = value.upper()[:2]
        facts[f.name] = value
        conf.setdefault(f.name, f.confidence)
    return facts, conf, problems


async def extract(transcript: str, known_facts: dict[str, Any], feedback: list[str] | None = None,
                  context: str = "") -> IntakeResult:
    """`context` is the rendered ContextPack (case state, glossary, lessons from earlier mis-hearings)."""
    s = get_settings()
    prompt = f"Known facts so far: {known_facts}\n\nConversation transcript:\n{transcript}"
    if context:
        prompt = f"{context}\n\n{prompt}"
    if feedback:
        prompt += "\n\nYour previous extraction had these problems; fix them:\n- " + "\n- ".join(feedback)
    return await gemini.structured(s.flash_model, prompt, IntakeResult, system=INTAKE_SYSTEM)
