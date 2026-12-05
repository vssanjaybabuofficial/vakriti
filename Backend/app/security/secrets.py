"""Secrets come from Google Secret Manager (the project's key vault), never from a .env file.

Backends:
  gcp - default. Reads `projects/<project>/secrets/<id>/versions/latest` with Application Default
        Credentials (`gcloud auth application-default login` locally, the service account on Cloud Run).
  env - tests/CI only. Reads plain environment variables so the suite runs offline.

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
}
_SECRET_ENV_VARS = {env for _, env in SECRETS.values()}


class SecretUnavailable(RuntimeError):
    pass


class SecretStore:
    def __init__(self, backend: str, project: str) -> None:
        if backend not in {"gcp", "env"}:
            raise ValueError(f"unknown secrets backend {backend!r}")
        if backend == "gcp" and not project:
            raise SecretUnavailable("VAKRITI_GCP_PROJECT must be set to read secrets from Secret Manager")
        self.backend, self.project = backend, project
        self._cache: dict[str, str] = {}
        self._client = None

    def get(self, name: str, default: str = "") -> str:
        """Return the secret's latest version, or `default` if it does not exist."""
        if name not in SECRETS:
            raise KeyError(f"unknown secret {name!r}")
        if name not in self._cache:
            self._cache[name] = self._fetch(name, default)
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
            return os.environ.get(env_var, default)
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
    return SecretStore(s.secrets_backend, s.gcp_project)
