"""Reference data: districts and CSC centres (scoped).

- citizens and platform admins: every district / centre (a citizen picks their district)
- district_officer: their district and its centres (to create operators there)
- csc_operator: their district and their own centre"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.auth.deps import current_user
from app.auth.users import AuthUser
from app.core import core
from app.store.entities import CscCentre, District

router = APIRouter(tags=["reference"])


def _all(user: AuthUser) -> bool:
    return user.legacy or user.role in {"citizen", "platform_admin"}


@router.get("/api/districts")
async def list_districts(user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    stmt = select(District).order_by(District.id)
    if not _all(user):
        stmt = stmt.where(District.id == (user.district_id or "-"))
    async with core.repo.sessions() as s:
        rows = (await s.execute(stmt)).scalars().all()
    return [{"id": d.id, "name": d.name, "state": d.state} for d in rows]


@router.get("/api/csc-centres")
async def list_centres(district_id: str | None = None, user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    stmt = select(CscCentre).order_by(CscCentre.id)
    if district_id:
        stmt = stmt.where(CscCentre.district_id == district_id)
    if not _all(user):
        if user.role == "csc_operator":
            stmt = stmt.where(CscCentre.id == (user.csc_id or "-"))
        else:
            stmt = stmt.where(CscCentre.district_id == (user.district_id or "-"))
    async with core.repo.sessions() as s:
        rows = (await s.execute(stmt)).scalars().all()
    return [{"id": c.id, "name": c.name, "district_id": c.district_id} for c in rows]
