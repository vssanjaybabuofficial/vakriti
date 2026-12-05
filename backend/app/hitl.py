"""Human-in-the-loop checkpoints. An agent awaits a request; the operator resolves it from the console."""
from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.events import bus


class HitlKind(StrEnum):
    OTP = "otp"
    AFFIDAVIT = "affidavit"
    SCHEME_CHOICE = "scheme_choice"
    FIELD_ENTRY = "field_entry"  # after repeated low-confidence ASR
    OVERRIDE = "override"  # out-of-policy
    ESCALATION = "escalation"  # grievance approval


@dataclass
class HitlRequest:
    id: str
    case_id: str
    kind: HitlKind
    prompt: str
    context: dict[str, Any] = field(default_factory=dict)
    future: asyncio.Future[dict[str, Any]] = field(repr=False, default=None)  # type: ignore[assignment]

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "case_id": self.case_id, "kind": self.kind.value, "prompt": self.prompt,
                "context": self.context}


class HitlManager:
    def __init__(self) -> None:
        self._pending: dict[str, HitlRequest] = {}

    def open(self, case_id: str, kind: HitlKind, prompt: str, **context: Any) -> HitlRequest:
        req = HitlRequest(f"H{secrets.token_hex(3)}", case_id, kind, prompt, context,
                          asyncio.get_running_loop().create_future())
        self._pending[req.id] = req
        bus.publish(case_id, "hitl_open", req.public())
        return req

    async def wait(self, req: HitlRequest, timeout: float | None = None) -> dict[str, Any]:
        try:
            return await asyncio.wait_for(asyncio.shield(req.future), timeout)
        finally:
            if req.future.done():
                self._pending.pop(req.id, None)

    def resolve(self, req_id: str, resolution: dict[str, Any]) -> HitlRequest:
        req = self._pending.pop(req_id)
        if not req.future.done():
            req.future.set_result(resolution)
        bus.publish(req.case_id, "hitl_resolved", {"id": req_id, "kind": req.kind.value,
                                                   "approved": resolution.get("approved", True)})
        return req

    def pending(self, case_id: str | None = None) -> list[HitlRequest]:
        return [r for r in self._pending.values() if case_id is None or r.case_id == case_id]


hitl = HitlManager()
