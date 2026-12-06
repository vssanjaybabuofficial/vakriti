"""Aadhaar / PII masking applied before anything is logged or persisted in clear text.

Local Verhoeff-validated regex masking runs always; Cloud DLP (Sensitive Data
Protection) can be layered on in production via `dlp_deidentify`.
"""
from __future__ import annotations

import re
from typing import Any

_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]

_AADHAAR_RE = re.compile(r"(?<!\d)([2-9]\d{3})[\s-]?(\d{4})[\s-]?(\d{4})(?!\d)")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{4})[\s-]?(\d{5})(?!\d)")

PII_FIELDS = {"aadhaar", "aadhaar_number", "otp", "phone", "mobile"}


def verhoeff_valid(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def mask_aadhaar(number: str) -> str:
    digits = re.sub(r"\D", "", number)
    return f"XXXX-XXXX-{digits[-4:]}" if len(digits) >= 4 else "XXXX"


def mask_text(text: str) -> str:
    def _aadhaar(m: re.Match[str]) -> str:
        digits = "".join(m.groups())
        return f"XXXX-XXXX-{digits[-4:]}" if verhoeff_valid(digits) else m.group(0)

    text = _AADHAAR_RE.sub(_aadhaar, text)
    return _PHONE_RE.sub(lambda m: f"XXXXXX{m.group(2)[-4:]}", text)


def mask_value(key: str, value: Any) -> Any:
    if key.lower() in PII_FIELDS and value is not None:
        if key.lower() == "otp":
            return "******"
        return mask_aadhaar(str(value)) if "aadhaar" in key.lower() else f"XXXXXX{str(value)[-4:]}"
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return mask_payload(value)
    if isinstance(value, list):
        return [mask_value(key, v) for v in value]
    return value


def mask_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {k: mask_value(k, v) for k, v in payload.items()}


def mask_aadhaar_text(text: str) -> str:
    """Only Verhoeff-valid Aadhaar numbers -> XXXX-XXXX-last4 (phone numbers and other ids stay readable)."""
    def _aadhaar(m: re.Match[str]) -> str:
        digits = "".join(m.groups())
        return f"XXXX-XXXX-{digits[-4:]}" if verhoeff_valid(digits) else m.group(0)

    return _AADHAAR_RE.sub(_aadhaar, text)


def mask_aadhaar_deep(value: Any) -> Any:
    """mask_aadhaar_text over every string in a JSON-like value; `aadhaar*` keys are always masked."""
    if isinstance(value, str):
        return mask_aadhaar_text(value)
    if isinstance(value, dict):
        return {k: (mask_aadhaar(str(v)) if "aadhaar" in str(k).lower() and v not in (None, "")
                    and not isinstance(v, dict | list) else mask_aadhaar_deep(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_aadhaar_deep(v) for v in value]
    return value
