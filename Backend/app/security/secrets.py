"""Secrets come from Google Secret Manager (the project's key vault), never from a .env file.

Backends:
  gcp - default. Reads `projects/<project>/secrets/<id>/versions/latest` with Application Default
        Credentials (`gcloud auth application-default login` locally, the service account on Cloud Run).
  env - local dev, tests and CI. Reads plain environment variables, then the gitignored
        `.env.secrets.local` file (VAKRITI_SECRETS_FILE) when present. Default when VAKRITI_ENV=local.

.env is for non-secret configuration only; `audit_env_file` warns if a secret has been put there.
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)

# logical name -> (Secret Manager secret id, env var used by the `env` backend)
SECRETS: dict[str, tuple[str, str]] = {
    "gemini_api_key": ("gemini-api-key", "GOOGLE_API_KEY"),
    "whatsapp_token": ("whatsapp-token", "VAKRITI_WHATSAPP_TOKEN"),
    "whatsapp_phone_id": ("whatsapp-phone-id", "VAKRITI_WHATSAPP_PHONE_ID"),
    "database_url": ("db-url", "VAKRITI_DATABASE_URL"),
    # Vakriti 2.0
    "portal_client_secret": ("portal-client-secret", "VAKRITI_PORTAL_CLIENT_SECRET"),
    "portal_webhook_secret": ("portal-webhook-secret", "VAKRITI_PORTAL_WEBHOOK_SECRET"),
    "whatsapp_app_secret": ("whatsapp-app-secret", "VAKRITI_WHATSAPP_APP_SECRET"),
    "whatsapp_verify_token": ("whatsapp-verify-token", "VAKRITI_WHATSAPP_VERIFY_TOKEN"),
    "dev_jwt_secret": ("dev-jwt-secret", "VAKRITI_DEV_JWT_SECRET"),
    "token_encryption_key": ("token-encryption-key", "VAKRITI_TOKEN_ENCRYPTION_KEY"),
    "tasks_dev_token": ("tasks-dev-token", "VAKRITI_TASKS_DEV_TOKEN"),
    "ivr_stream_key": ("ivr-stream-key", "VAKRITI_IVR_STREAM_KEY"),
    "twilio_auth_token": ("twilio-auth-token", "VAKRITI_TWILIO_AUTH_TOKEN"),  # X-Twilio-Signature (TwiML webhook)
}

# Development-only fallbacks, used ONLY when VAKRITI_ENV=local and the secret is not set anywhere. They let the
# whole product start on a laptop with no Google credentials and no secrets file. Never used in staging/prod.
LOCAL_DEFAULTS: dict[str, str] = {
    "dev_jwt_secret": "vakriti-local-dev-jwt-secret-change-me",
    "portal_client_secret": "dev-portal-client-secret",
    "portal_webhook_secret": "dev-portal-webhook-secret",
    "tasks_dev_token": "vakriti-local-task-token",
    "whatsapp_verify_token": "vakriti-dev",
    "ivr_stream_key": "vakriti-local-ivr-key",
}
_SECRET_ENV_VARS = {env for _, env in SECRETS.values()}


class SecretUnavailable(RuntimeError):
    pass


def read_secrets_file(path: str | Path | None) -> dict[str, str]:
    """Parse a KEY=VALUE file (the gitignored `.env.secrets.local`). Missing file -> {}."""
    if not path:
        return {}
    p = Path(path)
    if not p.is_absolute() and not p.exists():
        p = Path(__file__).resolve().parents[2] / p  # Backend/<file> when started from elsewhere
    if not p.exists():
        return {}
    out: dict[str, str] = {}
    for line in p.read_text().splitlines():
        key, sep, value = line.strip().partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if sep and key and not key.startswith("#") and value:
            out[key] = value
    return out


class SecretStore:
    def __init__(self, backend: str, project: str, secrets_file: str | Path | None = None,
                 local_defaults: bool = False) -> None:
        if backend not in {"gcp", "env"}:
            raise ValueError(f"unknown secrets backend {backend!r}")
        if backend == "gcp" and not project:
            raise SecretUnavailable("VAKRITI_GCP_PROJECT must be set to read secrets from Secret Manager")
        self.backend, self.project = backend, project
        self._cache: dict[str, str] = {}
        self._client = None
        self._file = read_secrets_file(secrets_file) if backend == "env" else {}
        self._local_defaults = local_defaults

    def get(self, name: str, default: str = "") -> str:
        """Return the secret's latest version, or `default` if it does not exist."""
        if name not in SECRETS:
            raise KeyError(f"unknown secret {name!r}")
        if name not in self._cache:
            value = self._fetch(name, default)
            if not value and self._local_defaults:
                value = LOCAL_DEFAULTS.get(name, value)
            self._cache[name] = value
        return self._cache[name]

    def require(self, name: str) -> str:
        value = self.get(name)
        if not value:
            secret_id, _ = SECRETS[name]
            raise SecretUnavailable(
                f"secret {secret_id!r} is empty or missing in project {self.project!r} (backend={self.backend})")
        return value

    def _fetch(self, name: str, default: str) -> str:
        secret_id, env_var = SECRETS[name]
        if self.backend == "env":
            return os.environ.get(env_var) or self._file.get(env_var) or default
        from google.api_core import exceptions as gexc
        from google.auth.exceptions import DefaultCredentialsError
        from google.cloud import secretmanager

        if self._client is None:
            try:
                self._client = secretmanager.SecretManagerServiceClient()
            except DefaultCredentialsError as exc:
                raise SecretUnavailable(
                    "no Google credentials to read Secret Manager: run `gcloud auth application-default login` "
                    "(locally) or attach a service account with roles/secretmanager.secretAccessor") from exc
        path = f"projects/{self.project}/secrets/{secret_id}/versions/latest"
        try:
            resp = self._client.access_secret_version(name=path)
        except gexc.NotFound:
            return default
        except gexc.PermissionDenied as exc:
            raise SecretUnavailable(f"no access to secret {secret_id!r}: grant roles/secretmanager.secretAccessor") from exc
        return resp.payload.data.decode().strip()


def audit_env_file(path: str | Path = ".env") -> list[str]:
    """Names of secret variables found in a .env file (they belong in Secret Manager)."""
    p = Path(path)
    if not p.exists():
        return []
    found = []
    for line in p.read_text().splitlines():
        key, sep, value = line.strip().partition("=")
        key, value = key.strip(), value.strip()
        if not sep or key.startswith("#") or key not in _SECRET_ENV_VARS or not value:
            continue
        if key == "VAKRITI_DATABASE_URL" and "@" not in value:  # local sqlite / no credentials: not a secret
            continue
        found.append(key)
    if found:
        log.warning("secrets found in %s (%s): move them to Secret Manager and delete them from the file",
                    p, ", ".join(found))
    return found


@lru_cache
def secrets() -> SecretStore:
    from app.config import get_settings

    s = get_settings()
    return SecretStore(s.secrets_backend_resolved(), s.gcp_project, s.secrets_file, local_defaults=s.is_local)
