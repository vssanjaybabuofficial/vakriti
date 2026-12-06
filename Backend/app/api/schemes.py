"""Schemes (public catalogue from the SchemeRegistry) and per-purpose consents."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app import consents
from app.api.common import load_client
from app.auth.deps import current_user
from app.auth.errors import api_error
from app.auth.users import AuthUser
from app.core import core
from app.rules.registry import public_view

router = APIRouter(tags=["schemes"])


@router.get("/api/schemes")
async def list_schemes() -> list[dict[str, Any]]:
    """Public: the active version of each public service (DHAS, DEP, DIC)."""
    return [public_view(s) for s in core.registry.public()]


@router.get("/api/consents")
async def list_consents(client_id: str = Query(...), user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    await load_client(client_id, user)
    async with core.repo.sessions() as s:
        from sqlalchemy import select

        from app.store.entities import Consent

        rows = (await s.execute(select(Consent).where(Consent.client_id == client_id)
                                .order_by(Consent.created_at))).scalars().all()
    return [consents.public_consent(c) for c in rows]


class ConsentIn(BaseModel):
    client_id: str
    purpose: str
    granted: bool
    language: str = "en"
    text_version: str = "v1"


@router.post("/api/consents")
async def give_consent(body: ConsentIn, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    if body.purpose not in consents.PURPOSES:
        raise api_error(422, "bad_purpose", f"purpose must be one of {', '.join(consents.PURPOSES)}")
    await load_client(body.client_id, user, "update")
    row = await consents.record(core.repo, body.client_id, body.purpose, body.granted, body.language,
                                body.text_version, None if user.legacy else user.id, user.actor)
    return consents.public_consent(row)
