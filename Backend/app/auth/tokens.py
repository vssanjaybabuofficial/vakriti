"""HS256 dev tokens (VAKRITI_AUTH_MODE=dev, local only). Signed with the `dev-jwt-secret` secret."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.config import get_settings
from app.security.secrets import secrets

ISSUER = "vakriti-dev"
AUDIENCE = "vakriti-api"


def _secret() -> str:
    return secrets().require("dev_jwt_secret")


def issue_dev_token(user: Any, ttl_hours: int | None = None) -> str:
    now = datetime.now(UTC)
    ttl = ttl_hours if ttl_hours is not None else get_settings().dev_token_ttl_hours
    claims = {"sub": user.id, "role": user.role, "district_id": user.district_id, "csc_id": user.csc_id,
              "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + timedelta(hours=ttl), "typ": "dev"}
    return jwt.encode(claims, _secret(), algorithm="HS256")


def verify_dev_token(token: str) -> dict[str, Any]:
    """Raises jwt.PyJWTError when invalid or expired."""
    return jwt.decode(token, _secret(), algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER)
