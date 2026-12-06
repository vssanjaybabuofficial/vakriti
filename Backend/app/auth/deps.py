"""FastAPI dependencies: current_user, require_role, require_step_up, task auth, WebSocket first-frame auth."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import jwt
from fastapi import Depends, Request, WebSocket

from app.auth.errors import api_error, forbidden, unauthorized
from app.auth.limits import ProbeDetector, RateLimiter
from app.auth.users import LEGACY_USER, AuthUser
from app.config import get_settings
from app.core import core
from app.security.secrets import secrets

log = logging.getLogger(__name__)

limiter = RateLimiter(get_settings().rate_limit_per_min)
ip_limiter = RateLimiter(get_settings().rate_limit_per_min * 4)  # an office NAT can carry several users
probes = ProbeDetector(get_settings().probe_threshold)


def _bearer(header: str | None) -> str | None:
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


async def authenticate_token(token: str, app_check: str | None = None) -> AuthUser:
    """Verify a bearer token for the configured mode and return the (unblocked) user."""
    s = get_settings()
    mode = s.auth_mode_resolved()
    if mode == "none":
        return LEGACY_USER
    if core.users is None:
        raise unauthorized("auth not ready")
    if mode == "dev":
        try:
            claims = jwt.decode(token, options={"verify_signature": False})
            if claims.get("typ") != "dev":
                raise jwt.InvalidTokenError("not a dev token")
            from app.auth.tokens import verify_dev_token

            claims = verify_dev_token(token)
        except jwt.PyJWTError as exc:
            raise unauthorized("invalid or expired token") from exc
        user = await core.users.get(claims["sub"])
        if user is None:
            raise unauthorized("unknown user")
    else:
        from app.auth import firebase

        try:
            claims = await firebase.verify_id_token(token)
        except Exception as exc:
            raise unauthorized("invalid or revoked token") from exc
        if s.appcheck_enforce:
            if not app_check:
                raise unauthorized("app check token required")
            try:
                await firebase.verify_app_check(app_check)
            except Exception as exc:
                raise unauthorized("invalid app check token") from exc
        user = await core.users.from_firebase(claims)
    if user.status == "blocked":
        raise forbidden("account_blocked", "this account is blocked; contact your district office")
    if user.status == "deleted":
        raise unauthorized("account deleted")
    return user


async def current_user(request: Request) -> AuthUser:
    s = get_settings()
    if s.auth_mode_resolved() == "none":
        return LEGACY_USER
    token = _bearer(request.headers.get("authorization"))
    if not token:
        raise unauthorized()
    ip = request.client.host if request.client else "?"
    ip_limiter.check(f"ip:{ip}")
    user = await authenticate_token(token, request.headers.get("x-firebase-appcheck"))
    limiter.check(f"user:{user.id}")
    request.state.user = user
    return user


async def optional_user(request: Request) -> AuthUser | None:
    if not _bearer(request.headers.get("authorization")) and get_settings().auth_mode_resolved() != "none":
        return None
    return await current_user(request)


def require_role(*roles: str):
    async def dep(user: AuthUser = Depends(current_user)) -> AuthUser:
        if not user.legacy and user.role not in roles and user.role != "platform_admin":
            raise forbidden("forbidden", f"needs role: {', '.join(roles)}")
        return user

    return dep


def require_staff():
    return require_role("csc_operator", "district_officer", "platform_admin")


def require_step_up(user: AuthUser) -> None:
    """Sensitive actions (portal linking, document download, data deletion) need a recent OTP for citizens."""
    if user.role == "citizen" and not user.stepped_up():
        raise forbidden("step_up_required", "confirm with a fresh OTP first (POST /api/me/step-up)")


async def require_task_auth(request: Request) -> None:
    """/tasks/*: OIDC token from Cloud Tasks/Scheduler in the cloud; X-Dev-Task shared header locally."""
    s = get_settings()
    if s.auth_mode_resolved() == "none":
        return
    if s.is_local:
        expected = secrets().get("tasks_dev_token")
        if expected and request.headers.get("x-dev-task") == expected:
            return
    token = _bearer(request.headers.get("authorization"))
    if token and (not s.is_local or s.tasks_sa):
        try:
            from google.auth.transport import requests as greq
            from google.oauth2 import id_token

            for audience in dict.fromkeys(a for a in (s.public_api_url, s.worker_url) if a):
                try:
                    claims = await asyncio.to_thread(id_token.verify_oauth2_token, token, greq.Request(), audience)
                except ValueError:
                    continue  # wrong audience: try the worker URL (Cloud Tasks targets it)
                if not s.tasks_sa or claims.get("email") == s.tasks_sa:
                    return
        except Exception:  # noqa: BLE001
            log.warning("task OIDC verification failed")
    raise unauthorized("task authentication required")


async def ws_authenticate(ws: WebSocket, timeout: float = 10.0) -> AuthUser | None:
    """Accept, then require {"type":"auth","token":"..."} as the first frame. Closes with 4401 when invalid."""
    await ws.accept()
    if get_settings().auth_mode_resolved() == "none":
        return LEGACY_USER
    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout)
        msg: dict[str, Any] = json.loads(raw)
        if msg.get("type") != "auth" or not msg.get("token"):
            raise ValueError("first frame must be an auth frame")
        user = await authenticate_token(str(msg["token"]), msg.get("app_check"))
    except Exception as exc:  # noqa: BLE001 - every failure is the same 4401 to the client
        log.info("websocket auth failed: %s", exc)
        await ws.close(code=4401)
        return None
    await ws.send_json({"type": "auth_ok", "user": {"id": user.id, "role": user.role}})
    return user


async def record_denial(request: Request, status: int) -> None:
    user = getattr(request.state, "user", None)
    if user is not None:
        await probes.denied(core.repo, user.id, request.url.path, status)


__all__ = ["api_error", "authenticate_token", "current_user", "optional_user", "record_denial", "require_role",
           "require_staff", "require_step_up", "require_task_auth", "ws_authenticate"]
