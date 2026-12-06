"""Delegated (assistant) browser sessions: Bearer token -> one-time 60 s ticket -> draft-only cookie session."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import update

from ..models import DelegateTicket, Grant, utcnow
from ..security import new_token, sha256_hex
from ..web import DB, PageError, State, end_session, start_session
from .api import bearer

router = APIRouter()

TICKET_TTL = 60


@router.post("/delegate/session")
async def delegate_session(request: Request, db: DB, state: State) -> dict[str, object]:
    claims, grant = await bearer(request, db, state, "draft:write")
    ticket = new_token()
    db.add(DelegateTicket(ticket_hash=sha256_hex(ticket), grant_id=grant.id, user_id=grant.user_id,
                          expires_at=utcnow() + timedelta(seconds=TICKET_TTL)))
    await db.commit()
    return {"ticket": ticket, "expires_in": TICKET_TTL,
            "enter_url": f"{state.settings.base_url}/delegate/enter?ticket={ticket}"}


@router.get("/delegate/enter")
async def delegate_enter(request: Request, db: DB, state: State, ticket: str = "") -> Response:
    invalid = PageError(403, "Link expired", "This assistant link is invalid, already used or expired. "
                        "Ask the assistant to open the portal again.", "ticket-invalid")
    if not ticket:
        raise invalid
    ticket_hash = sha256_hex(ticket)
    # Atomically consume the ticket: only one request can flip used False -> True.
    result = await db.execute(
        update(DelegateTicket)
        .where(DelegateTicket.ticket_hash == ticket_hash, DelegateTicket.used.is_(False))
        .values(used=True)
    )
    await db.commit()
    row = await db.get(DelegateTicket, ticket_hash)
    if getattr(result, "rowcount", 0) != 1 or row is None or row.expires_at < utcnow():
        raise invalid
    grant = await db.get(Grant, row.grant_id)
    if grant is None or grant.revoked_at is not None or "draft:write" not in grant.scope.split():
        raise invalid
    response = RedirectResponse("/my", status_code=303)
    await end_session(request, db, None)
    await start_session(db, state, response, user_id=row.user_id, kind="delegate", stage="active",
                        grant_id=grant.id, minutes=state.settings.delegate_session_minutes)
    await db.commit()
    return response
