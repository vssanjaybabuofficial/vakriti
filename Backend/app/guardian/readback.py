"""Builds the spoken read-back ("Sari-aa?") in the citizen's language."""
from __future__ import annotations

from typing import Any

FIELD_LABELS: dict[str, dict[str, str]] = {
    "beneficiary_name": {"ta": "nōyāḷi peyar", "hi": "मरीज़ का नाम", "en": "beneficiary name"},
    "claim_amount": {"ta": "claim thogai", "hi": "क्लेम राशि", "en": "claim amount"},
    "hospital": {"ta": "maruthuvamanai", "hi": "अस्पताल", "en": "hospital"},
    "package": {"ta": "sigichai", "hi": "इलाज", "en": "procedure"},
    "ration_card_number": {"ta": "ration card en", "hi": "राशन कार्ड नंबर", "en": "ration card number"},
    "annual_family_income": {"ta": "varudaanthira kudumba varumaanam", "hi": "सालाना पारिवारिक आय",
                             "en": "annual family income"},
    "scheme": {"ta": "thittam", "hi": "योजना", "en": "scheme"},
}

CONFIRM_PROMPT = {"ta": "Sari-aa?", "hi": "सही है?", "en": "Is that correct?"}
INTRO = {
    "ta": "Naan ippo idhai pathivu seiya pogiren:",
    "hi": "मैं अब यह दर्ज करने जा रहा हूँ:",
    "en": "I am about to record the following:",
}


def indian_amount(value: Any) -> str:
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError):
        return str(value)
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return f"₹{'-' if n < 0 else ''}{s}"


def _fmt(field: str, value: Any) -> str:
    if field in {"claim_amount", "annual_family_income"}:
        return indian_amount(value)
    if field == "ration_card_number":
        digits = str(value)
        return " ".join(digits)  # spoken digit by digit
    return str(value)


def build_readback(changes: dict[str, Any], language: str = "ta",
                   labels: dict[str, dict[str, str]] | None = None) -> str:
    """`labels` (field -> {lang: label}) comes from the scheme YAML; FIELD_LABELS is the prototype default."""
    lang = language if language in CONFIRM_PROMPT else "en"
    parts = []
    for field, value in changes.items():
        label = ((labels or {}).get(field, {}).get(lang) or FIELD_LABELS.get(field, {}).get(lang)
                 or field.replace("_", " "))
        parts.append(f"{label}: {_fmt(field, value)}")
    return f"{INTRO[lang]} " + "; ".join(parts) + f". {CONFIRM_PROMPT[lang]}"
