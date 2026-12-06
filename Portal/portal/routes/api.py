"""API v1 for the Vakriti assistant (Bearer access tokens; scopes enforced here)."""

from __future__ import annotations

from typing import Any

import jwt
from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..lifecycle import refresh
from ..models import Application, Grant, RevokedJti, User
from ..state import PortalState
from ..web import DB, State, api_error

router = APIRouter()


async def bearer(request: Request, db: AsyncSession, state: PortalState, scope: str) -> tuple[dict[str, Any], Grant]:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise api_error(401, "unauthorized", "Bearer token required")
    try:
        claims = state.signer.verify(auth[7:].strip(), audience="demo-portal", issuer=state.settings.base_url)
    except jwt.ExpiredSignatureError as exc:
        raise api_error(401, "token_expired", "Access token expired") from exc
    except jwt.PyJWTError as exc:
        raise api_error(401, "invalid_token", "Invalid access token") from exc
    grant = await db.get(Grant, claims.get("gid", ""))
    if grant is None or grant.revoked_at is not None or grant.user_id != claims.get("sub"):
        raise api_error(401, "invalid_token", "Access has been revoked")
    if await db.get(RevokedJti, claims.get("jti", "")) is not None:
        raise api_error(401, "invalid_token", "Access token revoked")
    if await db.get(User, grant.user_id) is None:
        raise api_error(401, "invalid_token", "Unknown user")
    if scope not in str(claims.get("scope", "")).split():
        raise api_error(403, "insufficient_scope", f"This token does not have the {scope} scope")
    return claims, grant


def app_json(app: Application, base_url: str) -> dict[str, Any]:
    return {
        "draft_ref": app.draft_ref,
        "service_code": app.service_code,
        "state": app.state,
        "arn": app.arn,
        "status": app.status,
        "updated_at": app.updated_at.isoformat(timespec="seconds") + "Z",
        "url": f"{base_url}/my/applications/{app.draft_ref}",
    }


@router.get("/api/v1/applications")
async def list_applications(request: Request, db: DB, state: State) -> list[dict[str, Any]]:
    claims, grant = await bearer(request, db, state, "status:read")
    apps = (await db.scalars(
        select(Application).where(Application.owner_id == grant.user_id).order_by(Application.updated_at.desc())
    )).all()
    await refresh(db, state, [a for a in apps if a.state == "submitted"])
    return [app_json(a, state.settings.base_url) for a in apps]


@router.get("/api/v1/applications/{draft_ref}")
async def get_application(request: Request, draft_ref: str, db: DB, state: State) -> dict[str, Any]:
    claims, grant = await bearer(request, db, state, "status:read")
    app = await db.scalar(select(Application).where(Application.draft_ref == draft_ref.upper()))
    if app is None or app.owner_id != grant.user_id:
        raise api_error(404, "not_found", "Application not found")
    await refresh(db, state, [app])
    return app_json(app, state.settings.base_url)
