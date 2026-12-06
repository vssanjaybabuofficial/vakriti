"""JWT signing keys.

- Local (PORTAL_JWT_KMS_KEY empty): an RS256 key pair is generated on first use and stored in
  PORTAL_JWT_KEY_FILE (gitignored, mode 0600).
- Cloud (PORTAL_JWT_KMS_KEY set): KmsSigner below is the adapter for Cloud KMS asymmetric signing.
  It is NOT exercised by the test-suite; see the TODO notes inside.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Protocol

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class Signer(Protocol):
    kid: str

    def sign(self, claims: dict[str, Any]) -> str: ...
    def verify(self, token: str, *, audience: str, issuer: str) -> dict[str, Any]: ...
    def jwks(self) -> dict[str, Any]: ...


def _kid_for(public_key: rsa.RSAPublicKey) -> str:
    der = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()[:16]


def _jwk_for(public_key: rsa.RSAPublicKey, kid: str) -> dict[str, Any]:
    jwk = json.loads(RSAAlgorithm.to_jwk(public_key))
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return jwk


class LocalSigner:
    def __init__(self, key_file: str) -> None:
        path = Path(key_file)
        if path.exists():
            private_key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        else:
            private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            path.parent.mkdir(parents=True, exist_ok=True)
            pem = private_key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(pem)
        assert isinstance(private_key, rsa.RSAPrivateKey)
        self._private = private_key
        self._public = private_key.public_key()
        self.kid = _kid_for(self._public)

    def sign(self, claims: dict[str, Any]) -> str:
        return jwt.encode(claims, self._private, algorithm="RS256", headers={"kid": self.kid})

    def verify(self, token: str, *, audience: str, issuer: str) -> dict[str, Any]:
        return jwt.decode(token, self._public, algorithms=["RS256"], audience=audience, issuer=issuer)

    def jwks(self) -> dict[str, Any]:
        return {"keys": [_jwk_for(self._public, self.kid)]}


class KmsSigner:
    """ADAPTER (cloud): signs JWTs with a Cloud KMS asymmetric key (RSA_SIGN_PKCS1_2048_SHA256).

    PORTAL_JWT_KMS_KEY = projects/<p>/locations/<l>/keyRings/<r>/cryptoKeys/<k>/cryptoKeyVersions/<v>
    Requires the optional dependency `google-cloud-kms` (not installed for local dev).
    TODO(deploy): install google-cloud-kms, grant roles/cloudkms.signerVerifier to the portal SA,
    and add an integration test against a real key version.
    """

    def __init__(self, key_version: str) -> None:
        from google.cloud import kms  # type: ignore[import-not-found]  # noqa: PLC0415 - optional dependency

        self._client = kms.KeyManagementServiceClient()
        self._name = key_version
        pem = self._client.get_public_key(request={"name": key_version}).pem
        public_key = serialization.load_pem_public_key(pem.encode())
        assert isinstance(public_key, rsa.RSAPublicKey)
        self._public = public_key
        self.kid = _kid_for(public_key)

    def sign(self, claims: dict[str, Any]) -> str:
        header = {"alg": "RS256", "typ": "JWT", "kid": self.kid}
        signing_input = (
            _b64url(json.dumps(header, separators=(",", ":")).encode())
            + "."
            + _b64url(json.dumps(claims, separators=(",", ":")).encode())
        )
        digest = hashlib.sha256(signing_input.encode()).digest()
        resp = self._client.asymmetric_sign(request={"name": self._name, "digest": {"sha256": digest}})
        return signing_input + "." + _b64url(resp.signature)

    def verify(self, token: str, *, audience: str, issuer: str) -> dict[str, Any]:
        return jwt.decode(token, self._public, algorithms=["RS256"], audience=audience, issuer=issuer)

    def jwks(self) -> dict[str, Any]:
        return {"keys": [_jwk_for(self._public, self.kid)]}


def make_signer(kms_key: str, key_file: str) -> Signer:
    if kms_key:
        return KmsSigner(kms_key)
    return LocalSigner(key_file)


def access_token_claims(
    *, issuer: str, user_id: str, scope: str, client_id: str, grant_id: str, ttl: int
) -> dict[str, Any]:
    now = int(time.time())
    return {
        "iss": issuer,
        "aud": "demo-portal",
        "sub": user_id,
        "scope": scope,
        "client_id": client_id,
        "gid": grant_id,
        "iat": now,
        "nbf": now,
        "exp": now + ttl,
        "jti": uuid.uuid4().hex,
    }
