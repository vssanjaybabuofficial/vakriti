"""Firebase Auth (Identity Platform) ID-token and App Check verification via firebase-admin.

Roles come from custom claims {role, district_id, csc_id} plus the `users` table. Locally the Auth emulator
can be used (VAKRITI_AUTH_EMULATOR_HOST). Nothing here runs unless VAKRITI_AUTH_MODE=firebase."""
from __future__ import annotations

import asyncio
import os
from functools import lru_cache
from typing import Any

from app.config import get_settings


@lru_cache
def firebase_app() -> Any:
    import firebase_admin

    s = get_settings()
    if s.auth_emulator_host:
        os.environ.setdefault("FIREBASE_AUTH_EMULATOR_HOST", s.auth_emulator_host)
    options = {"projectId": s.firebase_project_id or s.gcp_project}
    try:
        return firebase_admin.get_app("vakriti")
    except ValueError:
        return firebase_admin.initialize_app(options=options, name="vakriti")


async def verify_id_token(token: str, check_revoked: bool = True) -> dict[str, Any]:
    """Claims of a valid Firebase ID token. Raises ValueError / firebase_admin errors when invalid or revoked."""
    from firebase_admin import auth

    emulator = bool(get_settings().auth_emulator_host)
    return await asyncio.to_thread(auth.verify_id_token, token, firebase_app(), check_revoked and not emulator)


async def verify_app_check(token: str) -> dict[str, Any]:
    from firebase_admin import app_check

    return await asyncio.to_thread(app_check.verify_token, token, firebase_app())


async def revoke_and_disable(firebase_uid: str, disabled: bool = True) -> None:
    """Used when an officer blocks an account: refresh tokens revoked and the Firebase user disabled."""
    from firebase_admin import auth

    def _do() -> None:
        auth.revoke_refresh_tokens(firebase_uid, app=firebase_app())
        auth.update_user(firebase_uid, disabled=disabled, app=firebase_app())

    await asyncio.to_thread(_do)


async def create_staff_user(email: str, name: str | None, claims: dict[str, Any]) -> str:
    """Officer/admin creates a staff account: a Firebase user (no password; the person sets one through the
    password-reset email and must enrol MFA) with role claims. Returns the Firebase uid."""
    from firebase_admin import auth

    def _do() -> str:
        try:
            rec = auth.get_user_by_email(email, app=firebase_app())
        except auth.UserNotFoundError:
            rec = auth.create_user(email=email, display_name=name or None, email_verified=False, disabled=False,
                                   app=firebase_app())
        auth.set_custom_user_claims(rec.uid, {k: v for k, v in claims.items() if v is not None}, app=firebase_app())
        return rec.uid

    return await asyncio.to_thread(_do)


async def enable_user(firebase_uid: str) -> None:
    """Unblock: the Firebase user can sign in again (old refresh tokens stay revoked)."""
    from firebase_admin import auth

    await asyncio.to_thread(auth.update_user, firebase_uid, disabled=False, app=firebase_app())
