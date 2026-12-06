"""Role prompts for the assistant (M6)."""
from __future__ import annotations

from typing import Any

from app.assistant.prompts.citizen import CITIZEN
from app.assistant.prompts.operator import OPERATOR

LANG_NAMES = {"en": "English", "ta": "Tamil", "hi": "Hindi"}


def system_prompt(role: str, language: str, schemes: list[Any], case_summary: str = "") -> str:
    services = "; ".join(f"{s.code} = {s.name('en')}" for s in schemes)
    template = CITIZEN if role == "citizen" else OPERATOR
    case = f"\nCURRENT CASE\n{case_summary}" if case_summary else ""
    return template.format(services=services, language=LANG_NAMES.get(language, "English"), case=case)
