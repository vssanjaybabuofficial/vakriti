"""Encryption at rest for portal refresh tokens and PKCE verifiers.

- VAKRITI_TOKEN_KMS_KEY set: envelope encryption. A fresh Fernet data key encrypts the value and Cloud KMS
  wraps the data key (REST API with Application Default Credentials). Stored as b"kms1:" + len + wrapped + body.
- Otherwise: Fernet with the `token-encryption-key` secret; locally (VAKRITI_ENV=local) a key derived from the
  dev JWT secret is used when no key is configured."""
from __future__ import annotations

import base64
import hashlib
import struct
from functools import lru_cache

from cryptography.fernet import Fernet

from app.config import get_settings
from app.security.secrets import SecretUnavailable, secrets

_KMS_PREFIX = b"kms1:"
_FERNET_PREFIX = b"fer1:"


class TokenCipher:
    def __init__(self, kms_key: str = "", fernet_key: str | None = None) -> None:
        self.kms_key = kms_key
        self._fernet = Fernet(fernet_key.encode()) if fernet_key else None

    # ------------------------------------------------------------------ public
    def encrypt(self, value: str) -> bytes:
        if self.kms_key:
            dek = Fernet.generate_key()
            wrapped = self._kms("encrypt", dek)
            return _KMS_PREFIX + struct.pack(">H", len(wrapped)) + wrapped + Fernet(dek).encrypt(value.encode())
        return _FERNET_PREFIX + self._local().encrypt(value.encode())

    def decrypt(self, blob: bytes) -> str:
        if blob.startswith(_KMS_PREFIX):
            body = blob[len(_KMS_PREFIX):]
            (n,) = struct.unpack(">H", body[:2])
            dek = self._kms("decrypt", body[2:2 + n])
            return Fernet(dek).decrypt(body[2 + n:]).decode()
        if blob.startswith(_FERNET_PREFIX):
            return self._local().decrypt(blob[len(_FERNET_PREFIX):]).decode()
        raise ValueError("unknown token envelope")

    # ------------------------------------------------------------------ backends
    def _local(self) -> Fernet:
        if self._fernet is None:
            raise SecretUnavailable("set the token-encryption-key secret or VAKRITI_TOKEN_KMS_KEY")
        return self._fernet

    def _kms(self, op: str, data: bytes) -> bytes:  # pragma: no cover - needs Cloud KMS
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloudkms"])
        session = AuthorizedSession(creds)
        field = "plaintext" if op == "encrypt" else "ciphertext"
        r = session.post(f"https://cloudkms.googleapis.com/v1/{self.kms_key}:{op}",
                         json={field: base64.b64encode(data).decode()}, timeout=10)
        r.raise_for_status()
        out = r.json()["ciphertext" if op == "encrypt" else "plaintext"]
        return base64.b64decode(out)


@lru_cache
def token_cipher() -> TokenCipher:
    s = get_settings()
    key = secrets().get("token_encryption_key")
    if not key and s.is_local:
        seed = secrets().get("dev_jwt_secret") or "vakriti-local"
        key = base64.urlsafe_b64encode(hashlib.sha256(b"vakriti-portal-tokens:" + seed.encode()).digest()).decode()
    return TokenCipher(s.token_kms_key, key or None)
