"""Portal settings (env prefix PORTAL_).

Non-secret config comes from the environment / .env. Secrets (session, OAuth client, webhook)
also come from env for local dev; in the cloud they are injected from Secret Manager as env vars.
The dev defaults below are refused when PORTAL_ENV is not "local".
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PORTAL_ROOT = Path(__file__).resolve().parent.parent

DEV_SESSION_SECRET = "dev-portal-session-secret-change-me"  # noqa: S105 - local dev default only
DEV_CLIENT_SECRET = "dev-portal-client-secret"  # noqa: S105 - local dev default only
DEV_WEBHOOK_SECRET = "dev-portal-webhook-secret"  # noqa: S105 - local dev default only

DEFAULT_REDIRECTS = ("vakriti://portal-linked", "http://localhost:5173/portal-linked")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PORTAL_", env_file=".env", extra="ignore")

    env: str = "local"
    base_url: str = "http://localhost:8090"
    database_url: str = "sqlite+aiosqlite:///./portal.db"
    bucket: str = ""
    upload_dir: str = str(PORTAL_ROOT / "uploads")
    dev_otp: bool = True
    vakriti_webhook_url: str = "http://localhost:8080/webhooks/portal"
    extra_redirects: str = ""

    jwt_kms_key: str = ""
    jwt_key_file: str = str(PORTAL_ROOT / ".keys" / "jwt_rs256.pem")

    session_secret: str = DEV_SESSION_SECRET
    client_secret: str = DEV_CLIENT_SECRET
    webhook_secret: str = DEV_WEBHOOK_SECRET

    client_id: str = "vakriti-assistant"
    rate_limit_per_min: int = 20
    session_ttl_minutes: int = 120
    delegate_session_minutes: int = 30
    access_token_ttl: int = 900
    refresh_token_days: int = 30
    seed_demo_users: bool = True

    @property
    def is_local(self) -> bool:
        return self.env == "local"

    @property
    def secure_cookies(self) -> bool:
        return not self.is_local

    @property
    def redirect_uris(self) -> list[str]:
        extra = [u.strip() for u in self.extra_redirects.split(",") if u.strip()]
        return [*DEFAULT_REDIRECTS, *extra]

    @model_validator(mode="after")
    def _refuse_dev_secrets_outside_local(self) -> Settings:
        if self.env != "local":
            weak = [
                name
                for name, value, default in (
                    ("PORTAL_SESSION_SECRET", self.session_secret, DEV_SESSION_SECRET),
                    ("PORTAL_CLIENT_SECRET", self.client_secret, DEV_CLIENT_SECRET),
                    ("PORTAL_WEBHOOK_SECRET", self.webhook_secret, DEV_WEBHOOK_SECRET),
                )
                if not value or value == default
            ]
            if weak:
                raise ValueError(f"Set real secrets outside local env: {', '.join(weak)}")
        # Note: PORTAL_DEV_OTP may stay true in a cloud demo deployment: there is no real SMS gateway.
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
