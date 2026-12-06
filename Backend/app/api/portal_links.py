"""Portal links (M9): OAuth2 + PKCE delegation to the citizen's portal account (draft:write status:read)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.common import load_client, load_link
from app.auth.deps import current_user, require_step_up
from app.auth.errors import api_error
from app.auth.users import AuthUser
from app.core import core
from app.portal_client.links import public_link

router = APIRouter(tags=["portal-links"])


class StartIn(BaseModel):
    client_id: str
    redirect_uri: str | None = None


@router.post("/api/portal-links/start")
async def start(body: StartIn, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    await load_client(body.client_id, user, "update")
    require_step_up(user)
    return await core.portal_links.start(user.id, body.client_id, body.redirect_uri)


class CompleteIn(BaseModel):
    code: str
    state: str


@router.post("/api/portal-links/complete")
async def complete(body: CompleteIn, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    pending = await core.portal_links.pending_by_state(body.state)
    if pending is None:
        raise api_error(409, "bad_state", "this link request has expired or was already used")
    await load_client(pending.client_id, user, "update")
    link = await core.portal_links.complete(user.id, body.code, body.state)
    return public_link(link)


@router.get("/api/portal-links")
async def list_links(client_id: str = Query(...), user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    await load_client(client_id, user)
    return [public_link(link) for link in await core.portal_links.list(client_id)]


@router.delete("/api/portal-links/{link_id}")
async def delete_link(link_id: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    link = await load_link(link_id, user, "update")
    if link.status == "active":
        await core.portal_links.revoke(link, None if user.legacy else user.id)
    return public_link(await core.portal_links.get(link_id))
