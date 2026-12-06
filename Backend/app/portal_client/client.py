"""HTTP client for the demo portal's OAuth and API endpoints (contract section 4)."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import httpx

SCOPES = "draft:write status:read"


class PortalError(RuntimeError):
    def __init__(self, status: int, body: str):
        super().__init__(f"portal returned {status}: {body[:200]}")
        self.status = status


class PortalClient:
    def __init__(self, base_url: str, client_id: str, client_secret: str, timeout: float = 15.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base = base_url.rstrip("/")
        self.client_id, self.client_secret = client_id, client_secret
        self.timeout, self.transport = timeout, transport

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base, timeout=self.timeout, transport=self.transport)

    @staticmethod
    def _check(r: httpx.Response) -> Any:
        if r.status_code >= 400:
            raise PortalError(r.status_code, r.text)
        return r.json()

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str, scope: str = SCOPES) -> str:
        q = {"response_type": "code", "client_id": self.client_id, "redirect_uri": redirect_uri, "scope": scope,
             "state": state, "code_challenge": code_challenge, "code_challenge_method": "S256"}
        return f"{self.base}/oauth/authorize?{urlencode(q)}"

    async def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> dict[str, Any]:
        async with self._http() as http:
            return self._check(await http.post("/oauth/token", data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
                "client_id": self.client_id, "client_secret": self.client_secret, "code_verifier": verifier}))

    async def refresh(self, refresh_token: str) -> dict[str, Any]:
        async with self._http() as http:
            return self._check(await http.post("/oauth/token", data={
                "grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": self.client_id,
                "client_secret": self.client_secret}))

    async def revoke(self, token: str) -> None:
        async with self._http() as http:
            await http.post("/oauth/revoke", data={"token": token, "client_id": self.client_id,
                                                   "client_secret": self.client_secret})

    async def delegate_ticket(self, access_token: str) -> str:
        async with self._http() as http:
            body = self._check(await http.post("/delegate/session",
                                               headers={"Authorization": f"Bearer {access_token}"}))
            return str(body["ticket"])

    async def applications(self, access_token: str) -> list[dict[str, Any]]:
        async with self._http() as http:
            return self._check(await http.get("/api/v1/applications",
                                              headers={"Authorization": f"Bearer {access_token}"}))

    async def application(self, access_token: str, draft_ref: str) -> dict[str, Any]:
        async with self._http() as http:
            return self._check(await http.get(f"/api/v1/applications/{draft_ref}",
                                              headers={"Authorization": f"Bearer {access_token}"}))
