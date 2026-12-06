"""Human checkpoints (scoped) and in-app notifications.

Approving an escalation checkpoint (SLA breached) sends the drafted grievance to the demo grievance inbox (M10)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.api.common import load_case
from app.auth.deps import current_user
from app.auth.errors import api_error, not_found
from app.auth.policy import allowed
from app.auth.users import AuthUser
from app.core import core
from app.hitl import HitlKind, HitlRequest
from app.notify import public_notification
from app.store.entities import Notification
from app.store.models import utcnow

router = APIRouter(tags=["hitl"])


def _visible_to(user: AuthUser, req: HitlRequest) -> bool:
    if user.legacy or user.role != "citizen":
        return True
    return req.audience == "citizen"


@router.get("/api/hitl")
async def hitl_pending(case_id: str | None = None, user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    if case_id:
        await load_case(case_id, user)
        reqs = core.hitl.pending(case_id)
    else:
        reqs = []
        for r in core.hitl.pending():
            case = await core.repo.get_case(r.case_id)
            if case is not None and allowed(user, "read", case):
                reqs.append(r)
    return [r.public() for r in reqs if _visible_to(user, r)]


async def send_grievance_if_approved(req: HitlRequest, resolution: dict[str, Any], by: str | None) -> str | None:
    if req.kind != HitlKind.ESCALATION or not resolution.get("approved", False):
        return None
    text = str(resolution.get("text") or req.context.get("draft") or "").strip()
    if not text or core.portal_sync is None:
        return None
    return await core.portal_sync.send_grievance(req.case_id, text, by)


async def on_escalation(req: HitlRequest, resolution: dict[str, Any]) -> None:
    """Restored-after-restart escalations: nobody awaits them, so the resolution is processed here."""
    await send_grievance_if_approved(req, resolution, resolution.get("_by"))


@router.post("/api/hitl/{req_id}")
async def hitl_resolve(req_id: str, body: dict[str, Any], user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    req = core.hitl.get(req_id)
    if req is None:
        raise not_found("checkpoint")
    await load_case(req.case_id, user, "hitl")  # officers may resolve checkpoints, not write on the case
    if not _visible_to(user, req):
        raise api_error(403, "forbidden", "this checkpoint is for the operator")
    if req.kind in {HitlKind.HOLD_REVIEW, HitlKind.OVERRIDE} and user.role == "citizen":
        raise api_error(403, "forbidden", "a CSC operator or officer resolves this checkpoint")
    resolution = body.get("resolution", body)  # contract: {resolution}; prototype console: the bare dict
    if not isinstance(resolution, dict):
        resolution = {"approved": bool(resolution), "value": resolution}
    by = None if user.legacy else user.id
    if req.kind == HitlKind.HOLD_REVIEW and resolution.get("approved", False):
        await core.checks.clear_hold(req.case_id, user, str(resolution.get("note") or "cleared from checkpoint"))
        return {"ok": True}
    req = core.hitl.resolve(req_id, {**resolution, "_by": by} if (req.restored or req.detached) else resolution,
                            by=by)
    await core.repo.append(req.case_id, f"hitl_{req.kind.value}", user.actor,
                           {k: v for k, v in resolution.items() if k not in {"text", "_by"}}, actor_user_id=by)
    sent = None
    if not (req.restored or req.detached):
        sent = await send_grievance_if_approved(req, resolution, by)
    return {"ok": True, **({"grievance_sent": True} if sent else {})}


@router.get("/api/notifications")
async def list_notifications(unread: bool = False, limit: int = Query(100, le=500),
                             user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    async with core.repo.sessions() as s:
        rows = (await s.execute(stmt.order_by(Notification.created_at.desc()).limit(limit))).scalars().all()
    return [public_notification(n) for n in rows]


@router.post("/api/notifications/{nid}/read")
async def read_notification(nid: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    async with core.repo.sessions() as s:
        n = await s.get(Notification, nid)
        if n is None or n.user_id != user.id:
            raise not_found("notification")
        n.read_at = n.read_at or utcnow()
        await s.commit()
        return public_notification(n)
