"""Document agent (Gemini Flash vision): quality checks, field extraction, name cross-match, affidavit."""
from __future__ import annotations

from typing import Any

from google.genai import types
from pydantic import BaseModel, Field

from app import gemini
from app.config import get_settings
from app.docs.names import name_similarity
from app.harness.loop import Verdict

DOC_TYPES = ["ration_card", "aadhaar", "hospital_estimate", "income_certificate", "ayushman_card", "other"]

VISION_SYSTEM = """You inspect photos of Indian identity and welfare documents taken on phones at a
CSC counter. Report document type, the holder/patient name exactly as printed (Latin script; transliterate
Tamil/Hindi if needed), key numbers, and quality problems: blur, cut-off edges, glare, missing or
illegible official seal/signature. Never guess unreadable values: leave them empty and lower confidence.
For Aadhaar, return only the last 4 digits."""


class DocInspection(BaseModel):
    doc_type: str = Field(description=" | ".join(DOC_TYPES))
    holder_name: str = ""
    other_names: list[str] = Field(default_factory=list, description="family members listed, if any")
    numbers: dict[str, str] = Field(default_factory=dict, description="e.g. ration_card_number, aadhaar_last4, amount")
    blurry: bool = False
    cut_off: bool = False
    seal_missing: bool = False
    glare: bool = False
    confidence: float = Field(ge=0, le=1)
    notes: str = ""


async def inspect(image: bytes, mime: str, expected_type: str | None, feedback: list[str],
                  context: str = "") -> DocInspection:
    s = get_settings()
    prompt = f"{context}\n\nInspect this document." if context else "Inspect this document."
    if expected_type:
        prompt += f" The operator says it should be a {expected_type}."
    if feedback:
        prompt += " Previous read had problems: " + "; ".join(feedback)
    return await gemini.structured(
        s.flash_model, [types.Part.from_bytes(data=image, mime_type=mime), prompt], DocInspection,
        system=VISION_SYSTEM,
    )


def verify_inspection(doc: DocInspection) -> Verdict:
    problems = [p for p, bad in (("blurry", doc.blurry), ("cut off", doc.cut_off), ("glare", doc.glare)) if bad]
    if problems:
        # Retaking a photo is a human action: ask the operator rather than burning retries.
        return Verdict(False, f"photo is {', '.join(problems)}; please retake", doc.confidence, needs_human=True)
    if doc.seal_missing and doc.doc_type in {"hospital_estimate", "income_certificate"}:
        return Verdict(False, "official seal/signature missing", doc.confidence, needs_human=True)
    return Verdict(True, f"{doc.doc_type} readable", doc.confidence)


def cross_check_names(beneficiary: str, docs: dict[str, dict[str, Any]], threshold: float = 0.92) -> list[dict[str, Any]]:
    """Return mismatches between the beneficiary name and each document's names."""
    mismatches = []
    for doc_type, info in docs.items():
        candidates = [info.get("holder_name", "")] + list(info.get("other_names", []))
        candidates = [c for c in candidates if c]
        if not candidates:
            continue
        best = max(candidates, key=lambda c: name_similarity(beneficiary, c))
        score = name_similarity(beneficiary, best)
        if score < threshold:
            mismatches.append({"doc_type": doc_type, "expected": beneficiary, "found": best, "score": score})
    return mismatches


AFFIDAVIT_SYSTEM = """Draft a short self-declaration affidavit (English, formal, Demo State format) stating
that the different spellings refer to one and the same person. Include placeholders [SIGNATURE], [DATE],
[PLACE]. Do not include Aadhaar numbers. Plain text, under 180 words."""


async def draft_affidavit(beneficiary: str, mismatches: list[dict[str, Any]], applicant: str | None) -> str:
    s = get_settings()
    variants = ", ".join(f"'{m['found']}' on the {m['doc_type'].replace('_', ' ')}" for m in mismatches)
    prompt = (f"Correct name: {beneficiary}. Variants: {variants}. Declarant: {applicant or beneficiary}.")
    return await gemini.text(s.flash_model, prompt, system=AFFIDAVIT_SYSTEM, temperature=0.2)
