"""OAuth2 + PKCE, JWKS, refresh rotation, revoke, delegate tickets, delegated sessions, API v1 scopes."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
import pytest
from sqlalchemy import update

from portal.models import DelegateTicket, utcnow
from portal.settings import DEV_CLIENT_SECRET

from .conftest import BASE, csrf_of, login
from .test_contract import fill_draft

REDIRECT = "vakriti://portal-linked"
CONSENT = ("Allow Vakriti assistant to prepare DRAFT applications and read their status. "
           "It can never submit, pay or change your profile.")


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


async def authorize(client: httpx.AsyncClient, challenge: str, *, scope: str = "draft:write status:read",
                    state: str = "xyz") -> str:
    query = urlencode({"response_type": "code", "client_id": "vakriti-assistant", "redirect_uri": REDIRECT,
                       "scope": scope, "state": state, "code_challenge": challenge,
                       "code_challenge_method": "S256"})
    page = await client.get(f"/oauth/authorize?{query}")
    assert page.status_code == 200, page.text
    assert CONSENT in page.text
    assert "form-action 'self' vakriti:" in page.headers["content-security-policy"]
    form = {k: v for k, v in parse_qs(query).items()}
    data = {k: v[0] for k, v in form.items()} | {"decision": "allow", "csrf_token": csrf_of(page.text)}
    r = await client.post("/oauth/authorize", data=data)
    assert r.status_code == 303
    loc = urlsplit(r.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == REDIRECT
    params = parse_qs(loc.query)
    assert params["state"] == [state]
    return params["code"][0]


async def exchange(client: httpx.AsyncClient, code: str, verifier: str) -> httpx.Response:
    return await client.post("/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
        "client_id": "vakriti-assistant", "client_secret": DEV_CLIENT_SECRET, "code_verifier": verifier,
    })


async def linked_tokens(client: httpx.AsyncClient, scope: str = "draft:write status:read") -> dict:
    await login(client)
    verifier, challenge = pkce()
    code = await authorize(client, challenge, scope=scope)
    r = await exchange(client, code, verifier)
    assert r.status_code == 200, r.text
    return r.json()


async def test_authorize_requires_login_first(client: httpx.AsyncClient) -> None:
    _, challenge = pkce()
    query = urlencode({"response_type": "code", "client_id": "vakriti-assistant", "redirect_uri": REDIRECT,
                       "scope": "draft:write status:read", "state": "s", "code_challenge": challenge,
                       "code_challenge_method": "S256"})
    r = await client.get(f"/oauth/authorize?{query}")
    assert r.status_code == 303 and r.headers["location"].startswith("/login?next=%2Foauth%2Fauthorize")
    # after login + OTP the user lands back on the consent page
    r = await login(client, next_url=f"/oauth/authorize?{query}")
    assert r.headers["location"].startswith("/oauth/authorize?")


async def test_authorize_rejects_unknown_redirect(client: httpx.AsyncClient) -> None:
    await login(client)
    _, challenge = pkce()
    query = urlencode({"response_type": "code", "client_id": "vakriti-assistant",
                       "redirect_uri": "https://evil.example/cb", "scope": "draft:write", "state": "s",
                       "code_challenge": challenge, "code_challenge_method": "S256"})
    r = await client.get(f"/oauth/authorize?{query}")
    assert r.status_code == 400 and "location" not in r.headers


async def test_pkce_flow_tokens_and_jwks(client: httpx.AsyncClient, settings) -> None:  # type: ignore[no-untyped-def]
    tokens = await linked_tokens(client)
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 900
    assert tokens["scope"] == "draft:write status:read"
    jwks = (await client.get("/.well-known/jwks.json")).json()
    key = jwt.PyJWK(jwks["keys"][0])
    claims = jwt.decode(tokens["access_token"], key.key, algorithms=["RS256"], audience="demo-portal")
    assert claims["sub"] == tokens["portal_user_ref"] == "U-DEMO0001"
    assert claims["scope"] == "draft:write status:read"
    assert 890 <= claims["exp"] - int(time.time()) <= 900
    assert jwt.get_unverified_header(tokens["access_token"])["kid"] == jwks["keys"][0]["kid"]


async def test_wrong_verifier_rejected(client: httpx.AsyncClient) -> None:
    await login(client)
    verifier, challenge = pkce()
    code = await authorize(client, challenge)
    r = await exchange(client, code, pkce()[0])
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    # the code is burnt even for the right verifier afterwards
    r = await exchange(client, code, verifier)
    assert r.status_code == 400


async def test_code_is_single_use_and_client_secret_checked(client: httpx.AsyncClient) -> None:
    await login(client)
    verifier, challenge = pkce()
    code = await authorize(client, challenge)
    bad = await client.post("/oauth/token", data={"grant_type": "authorization_code", "code": code,
                                                  "redirect_uri": REDIRECT, "client_id": "vakriti-assistant",
                                                  "client_secret": "nope", "code_verifier": verifier})
    assert bad.status_code == 401 and bad.json()["error"] == "invalid_client"
    assert (await exchange(client, code, verifier)).status_code == 200
    assert (await exchange(client, code, verifier)).status_code == 400


async def test_refresh_rotation_and_reuse_detection(client: httpx.AsyncClient) -> None:
    tokens = await linked_tokens(client)

    async def refresh(rt: str) -> httpx.Response:
        return await client.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": rt,
                                                       "client_id": "vakriti-assistant",
                                                       "client_secret": DEV_CLIENT_SECRET})

    r1 = await refresh(tokens["refresh_token"])
    assert r1.status_code == 200
    new = r1.json()
    assert new["refresh_token"] != tokens["refresh_token"]
    # old refresh token is dead after rotation; reusing it revokes the whole grant
    replay = await refresh(tokens["refresh_token"])
    assert replay.status_code == 400
    assert (await refresh(new["refresh_token"])).status_code == 400
    api = await client.get("/api/v1/applications", headers={"Authorization": f"Bearer {new['access_token']}"})
    assert api.status_code == 401


async def test_revoke_refresh_token_unlinks(client: httpx.AsyncClient) -> None:
    tokens = await linked_tokens(client)
    auth = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert (await client.get("/api/v1/applications", headers=auth)).status_code == 200
    r = await client.post("/oauth/revoke", data={"token": tokens["refresh_token"]})
    assert r.status_code == 200
    assert (await client.get("/api/v1/applications", headers=auth)).status_code == 401
    r = await client.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                                "client_id": "vakriti-assistant", "client_secret": DEV_CLIENT_SECRET})
    assert r.status_code == 400


async def test_connected_apps_revoke(client: httpx.AsyncClient) -> None:
    tokens = await linked_tokens(client)
    page = await client.get("/my/connected-apps")
    assert "Vakriti assistant" in page.text
    grant_id = jwt.decode(tokens["access_token"], options={"verify_signature": False})["gid"]
    r = await client.post(f"/my/connected-apps/{grant_id}/revoke", data={"csrf_token": csrf_of(page.text)})
    assert r.status_code == 303
    page = await client.get("/my/connected-apps")
    assert 'id="no-connected-apps"' in page.text
    r = await client.get("/api/v1/applications", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert r.status_code == 401


async def test_api_v1_requires_status_read(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/applications")).status_code == 401
    r = await client.get("/api/v1/applications", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "invalid_token"
    tokens = await linked_tokens(client, scope="draft:write")
    r = await client.get("/api/v1/applications", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert r.status_code == 403
    assert r.json() == {"detail": {"code": "insufficient_scope",
                                   "message": "This token does not have the status:read scope"}}


async def test_api_v1_list_and_detail(client: httpx.AsyncClient) -> None:
    tokens = await linked_tokens(client)
    ref = await fill_draft(client, "DHAS")
    auth = {"Authorization": f"Bearer {tokens['access_token']}"}
    items = (await client.get("/api/v1/applications", headers=auth)).json()
    assert len(items) == 1
    item = items[0]
    assert set(item) == {"draft_ref", "service_code", "state", "arn", "status", "updated_at", "url"}
    assert item["draft_ref"] == ref and item["state"] == "draft" and item["status"] == "draft" and item["arn"] is None
    assert item["url"] == f"{BASE}/my/applications/{ref}"
    one = await client.get(f"/api/v1/applications/{ref}", headers=auth)
    assert one.json() == item
    assert (await client.get("/api/v1/applications/DRF-NOPE0000", headers=auth)).status_code == 404


async def delegate_ticket(client: httpx.AsyncClient, access_token: str) -> str:
    r = await client.post("/delegate/session", headers={"Authorization": f"Bearer {access_token}"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["expires_in"] == 60
    return body["ticket"]


async def test_delegate_session_requires_draft_write(client: httpx.AsyncClient) -> None:
    assert (await client.post("/delegate/session")).status_code == 401
    tokens = await linked_tokens(client, scope="status:read")
    r = await client.post("/delegate/session", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert r.status_code == 403


async def test_delegate_ticket_is_one_time(client: httpx.AsyncClient, app) -> None:  # type: ignore[no-untyped-def]
    tokens = await linked_tokens(client)
    ticket = await delegate_ticket(client, tokens["access_token"])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as robot:
        r = await robot.get(f"/delegate/enter?ticket={ticket}")
        assert r.status_code == 303 and r.headers["location"] == "/my"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as robot2:
        r = await robot2.get(f"/delegate/enter?ticket={ticket}")
        assert r.status_code == 403
        assert 'id="ticket-invalid"' in r.text


async def test_delegate_ticket_expires(client: httpx.AsyncClient, app) -> None:  # type: ignore[no-untyped-def]
    tokens = await linked_tokens(client)
    ticket = await delegate_ticket(client, tokens["access_token"])
    async with app.state.portal.sessionmaker() as db:
        await db.execute(update(DelegateTicket).values(expires_at=utcnow() - timedelta(seconds=1)))
        await db.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as robot:
        r = await robot.get(f"/delegate/enter?ticket={ticket}")
        assert r.status_code == 403


@pytest.fixture
async def robot(client: httpx.AsyncClient, app):  # type: ignore[no-untyped-def]
    tokens = await linked_tokens(client)
    ticket = await delegate_ticket(client, tokens["access_token"])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
        r = await c.get(f"/delegate/enter?ticket={ticket}")
        assert r.status_code == 303
        c.tokens = tokens  # type: ignore[attr-defined]
        yield c


async def test_delegated_session_is_draft_only(robot: httpx.AsyncClient, client: httpx.AsyncClient) -> None:
    my = await robot.get("/my")
    assert my.status_code == 200
    assert '<span id="assistant-banner" role="status">Assistant session – draft only</span>' in my.text
    # the assistant can prepare a draft through the same form
    ref = await fill_draft(robot, "DIC", check_markup=False)
    review = await robot.get(f"/services/DIC/apply?draft={ref}&step=4")
    assert 'id="assistant-banner"' in review.text
    assert 'id="btn-pay"' not in review.text and 'id="btn-submit"' not in review.text
    assert 'id="btn-save-draft"' in review.text
    for path in (f"/pay/{ref}", f"/submit/{ref}", "/profile", "/my/connected-apps"):
        r = await robot.get(path)
        assert r.status_code == 403, path
        assert 'id="assistant-banner"' in r.text
    r = await robot.post(f"/submit/{ref}", data={"declaration": "yes", "csrf_token": csrf_of(review.text)})
    assert r.status_code == 403
    r = await robot.post(f"/pay/{ref}", data={"method": "upi", "csrf_token": csrf_of(review.text)})
    assert r.status_code == 403
    r = await robot.post("/profile", data={"name": "Hacked", "csrf_token": csrf_of(review.text)})
    assert r.status_code == 403
    # the citizen sees the draft marked as prepared by the assistant, with pay/submit available
    mine = await client.get("/my")
    assert ref in mine.text and 'data-created-by="delegate:vakriti"' in mine.text
    own_review = await client.get(f"/services/DIC/apply?draft={ref}&step=4")
    assert 'id="btn-pay"' in own_review.text and 'id="btn-submit"' in own_review.text
    assert 'id="assistant-banner"' not in own_review.text
    api = await client.get(f"/api/v1/applications/{ref}",
                           headers={"Authorization": f"Bearer {robot.tokens['access_token']}"})  # type: ignore[attr-defined]
    assert api.json()["state"] == "draft"


async def test_revoking_grant_ends_delegated_session(robot: httpx.AsyncClient, client: httpx.AsyncClient) -> None:
    assert (await robot.get("/my")).status_code == 200
    await client.post("/oauth/revoke", data={"token": robot.tokens["refresh_token"]})  # type: ignore[attr-defined]
    r = await robot.get("/my")
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
