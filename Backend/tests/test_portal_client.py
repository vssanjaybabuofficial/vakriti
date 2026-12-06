"""M9/M10: OAuth2 + PKCE portal linking (tokens encrypted at rest, rotation, revoke), polling fallback and the
signed portal webhook (accept + reject), WhatsApp webhook signature."""
import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlparse

import httpx

from app import consents
from app.portal_client import pkce
from app.store.entities import PortalDraft, PortalLink
from tests.conftest import hdr, login, reset_settings

WEBHOOK_SECRET = "dev-portal-webhook-secret"


class FakePortal:
    """The contract's /oauth/* and /api/v1/applications endpoints, in memory."""

    def __init__(self) -> None:
        self.codes: dict[str, str] = {}  # code -> challenge
        self.refresh = {"rt-1"}
        self.revoked: set[str] = set()
        self.apps = {"DRF-9": {"draft_ref": "DRF-9", "service_code": "DIC", "state": "submitted",
                               "status": "under_review", "arn": "DS-DIC-2026-00009"}}
        self.n = 1

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            form = parse_qs(request.content.decode())
            f = {k: v[0] for k, v in form.items()}
            if f.get("client_secret") != "dev-portal-client-secret":
                return httpx.Response(401, json={"error": "invalid_client"})
            if f["grant_type"] == "authorization_code":
                if pkce.challenge(f["code_verifier"]) != self.codes.pop(f["code"], None):
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(200, json={"access_token": "at-1", "token_type": "Bearer", "expires_in": 900,
                                                 "refresh_token": "rt-1", "scope": "draft:write status:read",
                                                 "portal_user_ref": "PU-1"})
            if f["grant_type"] == "refresh_token":
                if f["refresh_token"] not in self.refresh:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                self.refresh.discard(f["refresh_token"])  # rotation
                self.n += 1
                new = f"rt-{self.n}"
                self.refresh.add(new)
                return httpx.Response(200, json={"access_token": f"at-{self.n}", "expires_in": 900,
                                                 "refresh_token": new, "token_type": "Bearer"})
        if request.url.path == "/oauth/revoke":
            self.revoked.add(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200, json={})
        if request.url.path.startswith("/api/v1/applications/"):
            ref = request.url.path.rsplit("/", 1)[1]
            return httpx.Response(200, json=self.apps[ref]) if ref in self.apps else httpx.Response(404)
        return httpx.Response(404)


async def test_oauth_pkce_link_flow(api, services):
    fake = FakePortal()
    services.portal_links.client.transport = httpx.MockTransport(fake.handler)
    h = await login(api, "citizen")
    cid = h["_user"]["self_client_id"]
    await api.post("/api/me/step-up", headers=hdr(h), json={"otp_token": "123456"})
    start = (await api.post("/api/portal-links/start", headers=hdr(h),
                            json={"client_id": cid, "redirect_uri": "http://localhost:5173/portal-linked"})).json()
    q = {k: v[0] for k, v in parse_qs(urlparse(start["authorize_url"]).query).items()}
    assert q["scope"] == "draft:write status:read" and q["code_challenge_method"] == "S256"
    fake.codes["CODE-1"] = q["code_challenge"]  # the citizen approves on the portal

    other = await login(api, "citizen", phone="+919000000002")
    r = await api.post("/api/portal-links/complete", headers=hdr(other), json={"code": "CODE-1", "state": q["state"]})
    assert r.status_code == 403  # someone else cannot finish my link
    r = await api.post("/api/portal-links/complete", headers=hdr(h), json={"code": "CODE-1", "state": q["state"]})
    assert r.status_code == 200, r.text
    link = r.json()
    assert link["status"] == "active" and link["portal_user_ref"] == "PU-1"
    r = await api.post("/api/portal-links/complete", headers=hdr(h), json={"code": "CODE-1", "state": q["state"]})
    assert r.status_code == 409  # state is one-time

    async with services.repo.sessions() as s:
        row = await s.get(PortalLink, link["id"])
    assert row.refresh_token_enc and b"rt-1" not in row.refresh_token_enc and row.code_verifier_enc is None
    # refresh rotates and stores the new refresh token (encrypted)
    services.portal_links._access.clear()
    assert await services.portal_links.access_token(row) == "at-2"
    async with services.repo.sessions() as s:
        row = await s.get(PortalLink, link["id"])
    assert services.portal_links.cipher.decrypt(row.refresh_token_enc) == "rt-2"

    # polling fallback: an open draft is updated from GET /api/v1/applications/{ref}
    case = await services.repo.create_case(client_id=cid, owner_user_id=h["_user"]["id"], scheme="DIC",
                                           scheme_version="dic_v1", status="draft_saved")
    async with services.repo.sessions() as s:
        s.add(PortalDraft(case_id=case.id, link_id=link["id"], service_code="DIC", draft_ref="DRF-9",
                          state="draft", status="draft"))
        await s.commit()
    r = await api.post("/tasks/track", headers={"X-Dev-Task": "vakriti-local-task-token"})
    assert r.status_code == 200 and r.json()["polled"][0]["status"] == "under_review"
    case = await services.repo.get_case(case.id)
    assert case.status == "under_review" and case.arn == "DS-DIC-2026-00009"

    r = await api.delete(f"/api/portal-links/{link['id']}", headers=hdr(h))
    assert r.json()["status"] == "revoked" and "rt-2" in fake.revoked


def sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def test_portal_webhook_signature(api, services):
    user = await services.users.dev_login({"role": "citizen", "phone": "+919000000001"})
    await consents.record(services.repo, user.self_client_id, "notify", True, "en", "v1", user.id, "citizen")
    case = await services.repo.create_case(client_id=user.self_client_id, owner_user_id=user.id, scheme="DHAS",
                                           scheme_version="dhas_v1", status="draft_saved")
    async with services.repo.sessions() as s:
        s.add(PortalDraft(case_id=case.id, service_code="DHAS", draft_ref="DRF-1", state="draft", status="draft"))
        await s.commit()
    body = json.dumps({"event": "application.submitted", "draft_ref": "DRF-1", "arn": "DS-DHAS-2026-00042",
                       "status": "submitted", "service_code": "DHAS", "ts": "2026-12-05T10:00:00Z"}).encode()
    # rejected: no signature, wrong secret, tampered body
    assert (await api.post("/webhooks/portal", content=body)).status_code == 401
    r = await api.post("/webhooks/portal", content=body, headers={"X-Portal-Signature": sign(body, "wrong")})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "bad_signature"
    tampered = body.replace(b"00042", b"00043")
    assert (await api.post("/webhooks/portal", content=tampered,
                           headers={"X-Portal-Signature": sign(body)})).status_code == 401
    assert (await services.repo.get_case(case.id)).status == "draft_saved"
    # accepted
    r = await api.post("/webhooks/portal", content=body, headers={"X-Portal-Signature": sign(body)})
    assert r.status_code == 200 and r.json()["changed"] is True
    case = await services.repo.get_case(case.id)
    assert case.status == "submitted" and case.arn == "DS-DHAS-2026-00042"
    # replay is harmless
    r = await api.post("/webhooks/portal", content=body, headers={"X-Portal-Signature": sign(body)})
    assert r.json()["changed"] is False
    h = await login(api, "citizen")
    notes = (await api.get("/api/notifications", headers=hdr(h))).json()
    assert [n["kind"] for n in notes] == ["status_submitted"]
    assert "whatsapp" in notes[0]["channels"]  # template sent (simulated without a WhatsApp token)


async def test_whatsapp_webhook_signature(api, monkeypatch):
    payload = json.dumps({"entry": []}).encode()
    assert (await api.post("/webhooks/whatsapp", content=payload)).status_code == 200  # local, no app secret
    monkeypatch.setenv("VAKRITI_WHATSAPP_APP_SECRET", "meta-secret")
    reset_settings()
    assert (await api.post("/webhooks/whatsapp", content=payload)).status_code == 401
    r = await api.post("/webhooks/whatsapp", content=payload,
                       headers={"X-Hub-Signature-256": sign(payload, "meta-secret")})
    assert r.status_code == 200
    r = await api.get("/webhooks/whatsapp", params={"hub.verify_token": "vakriti-dev", "hub.challenge": "42"})
    assert r.text == "42"
    assert (await api.get("/webhooks/whatsapp", params={"hub.verify_token": "x"})).status_code == 403
