"""Human-in-the-loop checkpoints. An agent awaits a request; a human (operator, citizen or officer) resolves it.

Storage is pluggable: in-memory by default (tests, prototype), the `hitl_requests` table in the app. After a
restart, open requests are restored from the table; nobody awaits their futures any more, so handlers
registered with `on(kind, handler)` process their resolutions instead."""
from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.events import bus

log = logging.getLogger(__name__)


class HitlKind(StrEnum):
    OTP = "otp"
    AFFIDAVIT = "affidavit"
    SCHEME_CHOICE = "scheme_choice"
    FIELD_ENTRY = "field_entry"  # after repeated low-confidence ASR
    OVERRIDE = "override"  # out-of-policy
    ESCALATION = "escalation"  # grievance approval
    HOLD_REVIEW = "hold_review"  # fraud checks put the case on hold: originals must be checked


@dataclass
class HitlRequest:
    id: str
    case_id: str
    kind: HitlKind
    prompt: str
    context: dict[str, Any] = field(default_factory=dict)
    future: asyncio.Future[dict[str, Any]] = field(repr=False, default=None)  # type: ignore[assignment]
    audience: str = "operator"  # citizen | operator | officer
    restored: bool = False
    detached: bool = False  # nobody awaits it: the `on(kind)` handler processes the resolution

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "case_id": self.case_id, "kind": self.kind.value, "prompt": self.prompt,
                "context": self.context, "audience": self.audience}


Handler = Callable[[HitlRequest, dict[str, Any]], Awaitable[None]]


class HitlStore:
    """In-memory (no-op) store."""

    async def save(self, req: HitlRequest) -> None: ...

    async def resolve(self, req_id: str, resolution: dict[str, Any], by: str | None) -> None: ...

    async def load_open(self) -> list[HitlRequest]:
        return []


class DbHitlStore(HitlStore):
    def __init__(self, repo: Any) -> None:
        self.repo = repo

    async def save(self, req: HitlRequest) -> None:
        from app.store.entities import HitlRow

        async with self.repo.sessions() as s:
            s.add(HitlRow(id=req.id, case_id=req.case_id, kind=req.kind.value, audience=req.audience,
                          prompt=req.prompt, context=_jsonable(req.context)))
            await s.commit()

    async def resolve(self, req_id: str, resolution: dict[str, Any], by: str | None) -> None:
        from app.store.entities import HitlRow
        from app.store.models import utcnow

        async with self.repo.sessions() as s:
            row = await s.get(HitlRow, req_id)
            if row is not None and row.status == "open":
                safe = {k: ("******" if k == "otp" else v) for k, v in resolution.items()}
                row.status, row.resolution, row.resolved_by, row.resolved_at = "resolved", safe, by, utcnow()
                await s.commit()

    async def load_open(self) -> list[HitlRequest]:
        from sqlalchemy import select

        from app.store.entities import HitlRow

        async with self.repo.sessions() as s:
            rows = (await s.execute(select(HitlRow).where(HitlRow.status == "open"))).scalars().all()
        return [HitlRequest(r.id, r.case_id, HitlKind(r.kind), r.prompt, dict(r.context or {}), None,  # type: ignore[arg-type]
                            r.audience, restored=True) for r in rows]


def _jsonable(value: Any) -> Any:
    import json

    return json.loads(json.dumps(value, default=str))


class HitlManager:
    def __init__(self, store: HitlStore | None = None) -> None:
        self._pending: dict[str, HitlRequest] = {}
        self.store = store or HitlStore()
        self._handlers: dict[HitlKind, Handler] = {}
        self._bg: set[asyncio.Task[Any]] = set()

    def _spawn(self, coro: Awaitable[Any]) -> None:
        t = asyncio.ensure_future(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    def on(self, kind: HitlKind, handler: Handler) -> None:
        """Handle resolutions of requests nobody awaits (restored after a restart, or fire-and-forget)."""
        self._handlers[kind] = handler

    def open(self, case_id: str, kind: HitlKind, prompt: str, *, audience: str = "operator",
             detached: bool = False, **context: Any) -> HitlRequest:
        req = HitlRequest(f"H{secrets.token_hex(6)}", case_id, kind, prompt, context,
                          asyncio.get_running_loop().create_future(), audience, detached=detached)
        self._pending[req.id] = req
        self._spawn(self.store.save(req))
        bus.publish(case_id, "hitl_open", req.public())
        return req

    async def wait(self, req: HitlRequest, timeout: float | None = None) -> dict[str, Any]:
        try:
            return await asyncio.wait_for(asyncio.shield(req.future), timeout)
        finally:
            if req.future.done():
                self._pending.pop(req.id, None)

    def resolve(self, req_id: str, resolution: dict[str, Any], by: str | None = None) -> HitlRequest:
        req = self._pending.pop(req_id)
        if req.future is not None and not req.future.done():
            req.future.set_result(resolution)
        self._spawn(self.store.resolve(req_id, resolution, by))
        handler = self._handlers.get(req.kind)
        if handler is not None and (req.restored or req.detached):
            self._spawn(handler(req, resolution))
        bus.publish(req.case_id, "hitl_resolved", {"id": req_id, "kind": req.kind.value,
                                                   "approved": resolution.get("approved", True)})
        return req

    def get(self, req_id: str) -> HitlRequest | None:
        return self._pending.get(req_id)

    def pending(self, case_id: str | None = None) -> list[HitlRequest]:
        return [r for r in self._pending.values() if case_id is None or r.case_id == case_id]

    async def restore(self) -> int:
        """Load open requests from the store (after a restart)."""
        n = 0
        for req in await self.store.load_open():
            if req.id not in self._pending:
                self._pending[req.id] = req
                n += 1
        return n


hitl = HitlManager()
