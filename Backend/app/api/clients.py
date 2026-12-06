"""Clients: a citizen's own "self" client or a CSC walk-in client."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app import consents
from app.api.cases import hold_reason
from app.api.common import load_client
from app.auth.deps import current_user
from app.auth.errors import api_error
from app.auth.policy import authorize
from app.auth.users import LANGS, AuthUser
from app.core import core
from app.docs.service import public_document
from app.store.entities import Client, District
from app.store.models import Case

router = APIRouter(tags=["clients"])


def public_client(c: Client) -> dict[str, Any]:
    return {"id": c.id, "name": c.name, "phone": c.phone, "language": c.language, "district_id": c.district_id,
            "csc_id": c.csc_id, "owner_user_id": c.owner_user_id, "self": bool((c.profile or {}).get("self")),
            "created_at": c.created_at.isoformat() if c.created_at else None}


def case_summary(c: Case) -> dict[str, Any]:
    return {"id": c.id, "client_id": c.client_id, "scheme": c.scheme, "status": c.status, "arn": c.arn,
            "risk_score": c.risk_score or 0, "created_at": c.created_at.isoformat() if c.created_at else None}


@router.get("/api/clients")
async def list_clients(q: str | None = None, limit: int = Query(100, le=500),
                       user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    authorize(user, "list_clients")
    stmt = select(Client).where(Client.deleted_at.is_(None))
    if not user.legacy and user.role == "csc_operator":
        stmt = stmt.where(Client.csc_id == user.csc_id)
    elif not user.legacy and user.role == "district_officer":
        stmt = stmt.where(Client.district_id == user.district_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Client.name.ilike(like), Client.phone.ilike(like), Client.id == q.strip()))
    async with core.repo.sessions() as s:
        rows = (await s.execute(stmt.order_by(Client.created_at.desc()).limit(limit))).scalars().all()
        ids = [c.id for c in rows]
        counts = dict((await s.execute(select(Case.client_id, func.count(Case.id)).where(Case.client_id.in_(ids))
                                       .group_by(Case.client_id))).all()) if ids else {}
    return [{**public_client(c), "case_count": int(counts.get(c.id, 0))} for c in rows]


class ClientIn(BaseModel):
    name: str
    phone: str | None = None
    language: str = "en"
    district_id: str | None = None


@router.post("/api/clients")
async def create_client(body: ClientIn, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    authorize(user, "create_client")
    if body.language not in LANGS:
        raise api_error(422, "bad_language", "language must be en, ta or hi")
    district_id = user.district_id if user.role == "csc_operator" else body.district_id
    async with core.repo.sessions() as s:
        if district_id and await s.get(District, district_id) is None:
            raise api_error(422, "bad_district", "unknown district_id")
        client = Client(name=body.name.strip()[:128], phone=(body.phone or "").replace(" ", "") or None,
                        language=body.language, district_id=district_id,
                        csc_id=user.csc_id if user.role == "csc_operator" else None,
                        created_by=None if user.legacy else user.id, profile={})
        s.add(client)
        await s.commit()
    await core.repo.append_subject("client", client.id, "client_created", user.actor, {"csc_id": client.csc_id},
                                   actor_user_id=None if user.legacy else user.id)
    return public_client(client)


@router.get("/api/clients/{client_id}")
async def get_client(client_id: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    client = await load_client(client_id, user)
    async with core.repo.sessions() as s:
        cases = (await s.execute(select(Case).where(Case.client_id == client_id)
                                 .order_by(Case.created_at.desc()))).scalars().all()
    docs = await core.documents.for_client(client_id)
    cons = await consents.latest(core.repo, client_id)
    names = {client.id: client.name}
    return {**public_client(client), "case_count": len(cases),
            "cases": [{**case_summary(c), "client_name": names[client.id], "hold_reason": hold_reason(c)}
                      for c in cases],
            "documents": [public_document(d) for d in docs],
            "consents": [consents.public_consent(c) for c in cons.values()]}


class ClientPatch(BaseModel):
    name: str | None = None
    phone: str | None = None
    language: str | None = None


@router.patch("/api/clients/{client_id}")
async def patch_client(client_id: str, body: ClientPatch, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    await load_client(client_id, user, "update")
    if body.language is not None and body.language not in LANGS:
        raise api_error(422, "bad_language", "language must be en, ta or hi")
    async with core.repo.sessions() as s:
        client = await s.get(Client, client_id)
        changed = []
        for key in ("name", "phone", "language"):
            value = getattr(body, key)
            if value is not None:
                setattr(client, key, value.strip()[:128] if isinstance(value, str) else value)
                changed.append(key)
        await s.commit()
    await core.repo.append_subject("client", client_id, "client_updated", user.actor, {"fields": changed},
                                   actor_user_id=None if user.legacy else user.id)
    return public_client(client)
