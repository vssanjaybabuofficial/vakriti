"""Citizen flow end-to-end: register, login + OTP, apply, pay, submit, status clock, query, webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
import re

import httpx

from .conftest import DEV_OTP_RE, Receiver, csrf_of, get_csrf, login
from .test_contract import fill_draft

ARN_RE = re.compile(r'<strong id="arn">(DS-(?:DHAS|DEP|DIC)-2026-\d{5})</strong>')


async def submit(client: httpx.AsyncClient, ref: str) -> str:
    page = await client.get(f"/submit/{ref}")
    assert page.status_code == 200, page.text
    assert 'id="f-declaration"' in page.text
    r = await client.post(f"/submit/{ref}", data={"declaration": "yes", "csrf_token": csrf_of(page.text)})
    assert r.status_code == 200, r.text
    otp = DEV_OTP_RE.search(r.text).group(1)  # type: ignore[union-attr]
    r = await client.post(f"/submit/{ref}/verify", data={"otp": otp, "csrf_token": csrf_of(r.text)})
    assert r.status_code == 200, r.text
    m = ARN_RE.search(r.text)
    assert m, r.text
    return m.group(1)


async def status_of(client: httpx.AsyncClient, arn: str) -> str:
    r = await client.get(f"/track?arn={arn}")
    m = re.search(r'id="status" data-status="([a-z_]+)"', r.text)
    assert m, r.text
    return m.group(1)


async def test_full_citizen_flow(client: httpx.AsyncClient, app, receiver: Receiver) -> None:  # type: ignore[no-untyped-def]
    # register
    token = await get_csrf(client, "/register")
    r = await client.post("/register", data={"name": "Kavya R", "mobile": "9876543210", "password": "secret123",
                                             "confirm_password": "secret123", "csrf_token": token})
    assert r.status_code == 303 and r.headers["location"].startswith("/login?registered=1")
    # login + OTP
    await login(client, mobile="9876543210", password="secret123")
    assert (await client.get("/my")).status_code == 200
    # apply + draft (DIC has a ₹60 fee)
    ref = await fill_draft(client, "DIC")
    # submit before paying is refused
    r = await client.get(f"/submit/{ref}")
    assert r.status_code == 402
    assert 'id="fee-required"' in r.text
    # pay
    page = await client.get(f"/pay/{ref}")
    assert page.status_code == 200
    assert "Pay ₹60 (demo)" in page.text
    r = await client.post(f"/pay/{ref}", data={"method": "upi", "csrf_token": csrf_of(page.text)})
    assert r.status_code == 303 and r.headers["location"] == f"/submit/{ref}?paid=1"
    # submit with declaration + OTP -> ARN
    arn = await submit(client, ref)
    assert re.fullmatch(r"DS-DIC-2026-\d{5}", arn)
    assert await status_of(client, arn) == "submitted"
    # status clock
    dev = await client.post("/dev/clock/advance?days=2")
    assert dev.status_code == 200
    assert await status_of(client, arn) == "under_review"
    await client.post("/dev/clock/advance?days=2")
    assert await status_of(client, arn) == "query_raised"
    await client.post("/dev/clock/advance?days=5")
    assert await status_of(client, arn) == "query_raised"  # waits for the citizen
    # respond to query
    detail = await client.get(f"/my/applications/{ref}")
    assert 'id="query-text"' in detail.text and 'id="f-query_response"' in detail.text
    r = await client.post(f"/my/applications/{ref}/respond",
                          data={"query_response": "Lived here for 12 years.", "csrf_token": csrf_of(detail.text)})
    assert r.status_code == 303
    assert await status_of(client, arn) == "under_review"
    await client.post("/dev/clock/advance?days=1")
    assert await status_of(client, arn) == "approved"
    await client.post("/dev/clock/advance?days=2")
    assert await status_of(client, arn) == "completed"

    await app.state.portal.webhooks.drain()
    events = [json.loads(req.content) for req in receiver.requests]
    assert events[0]["event"] == "application.submitted"
    assert events[0]["arn"] == arn and events[0]["draft_ref"] == ref and events[0]["service_code"] == "DIC"
    changes = [e["status"] for e in events if e["event"] == "application.status_changed"]
    assert changes == ["under_review", "query_raised", "under_review", "approved", "completed"]


async def test_free_service_pay_zero_and_submit(client: httpx.AsyncClient) -> None:
    await login(client)
    ref = await fill_draft(client, "DEP")
    review = await client.get(f"/services/DEP/apply?draft={ref}&step=4")
    assert "Pay ₹0 (demo)" in review.text
    arn = await submit(client, ref)  # fee 0: no payment needed
    assert arn.startswith("DS-DEP-2026-")
    # submitted applications can no longer be edited or re-submitted
    r = await client.get(f"/services/DEP/apply?draft={ref}&step=1")
    assert r.status_code == 303 and r.headers["location"] == f"/my/applications/{ref}"
    r = await client.get(f"/pay/{ref}")
    assert r.status_code == 409


async def test_webhook_hmac_signature(client: httpx.AsyncClient, app, receiver: Receiver, settings) -> None:  # type: ignore[no-untyped-def]
    await login(client)
    ref = await fill_draft(client, "DHAS")
    arn = await submit(client, ref)
    await app.state.portal.webhooks.drain()
    assert receiver.requests
    req = receiver.requests[0]
    assert str(req.url) == settings.vakriti_webhook_url
    expected = "sha256=" + hmac.new(settings.webhook_secret.encode(), req.content, hashlib.sha256).hexdigest()
    assert req.headers["X-Portal-Signature"] == expected
    body = json.loads(req.content)
    assert body["event"] == "application.submitted" and body["arn"] == arn and body["status"] == "submitted"
    assert set(body) == {"event", "draft_ref", "arn", "status", "service_code", "ts"}


async def test_webhook_retries_and_never_blocks(client: httpx.AsyncClient, app, receiver: Receiver) -> None:  # type: ignore[no-untyped-def]
    receiver.status = 500
    await login(client)
    ref = await fill_draft(client, "DEP")
    arn = await submit(client, ref)  # submit succeeds although the receiver fails
    assert arn
    await app.state.portal.webhooks.drain()
    assert len(receiver.requests) == 4  # 1 try + 3 retries
    assert app.state.portal.webhooks.failed == 1


async def test_wrong_otp_lockout_after_three(client: httpx.AsyncClient) -> None:
    token = await get_csrf(client, "/login")
    r = await client.post("/login", data={"mobile": "9000000002", "password": "demo1234", "csrf_token": token})
    assert r.status_code == 303
    for i in range(3):
        page = await client.get("/login/otp")
        assert page.status_code == 200, (i, page.status_code)
        r = await client.post("/login/otp", data={"otp": "000000" if "000000" not in page.text else "111111",
                                                  "csrf_token": csrf_of(page.text)})
    assert r.status_code == 423
    assert "locked" in r.text
    # even the right password is refused while locked
    token = await get_csrf(client, "/login")
    r = await client.post("/login", data={"mobile": "9000000002", "password": "demo1234", "csrf_token": token})
    assert r.status_code == 423


async def test_password_lockout_after_five(client: httpx.AsyncClient) -> None:
    for i in range(5):
        token = await get_csrf(client, "/login")
        r = await client.post("/login", data={"mobile": "9000000001", "password": f"wrong{i}", "csrf_token": token})
    assert r.status_code == 423
    token = await get_csrf(client, "/login")
    r = await client.post("/login", data={"mobile": "9000000001", "password": "demo1234", "csrf_token": token})
    assert r.status_code == 423
    assert 'id="form-error"' in r.text


async def test_dev_otp_latest(client: httpx.AsyncClient) -> None:
    token = await get_csrf(client, "/login")
    await client.post("/login", data={"mobile": "9000000001", "password": "demo1234", "csrf_token": token})
    page = await client.get("/login/otp")
    shown = DEV_OTP_RE.search(page.text).group(1)  # type: ignore[union-attr]
    r = await client.get("/dev/otp-latest")
    assert r.json()["otp"] == shown


async def test_logout(client: httpx.AsyncClient) -> None:
    await login(client)
    r = await client.get("/logout")
    assert r.status_code == 303
    r = await client.get("/my")
    assert r.status_code == 303 and r.headers["location"].startswith("/login?next=")


async def test_webhooks_for_one_application_arrive_in_order() -> None:
    """A clock skip emits several statuses at once; a retried earlier delivery must not land after a later one."""
    from types import SimpleNamespace

    from portal.state import WebhookDispatcher

    seen: list[tuple[str, str]] = []
    failed_once: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        key = f"{body['draft_ref']}:{body['status']}"
        if body["status"] == "under_review" and key not in failed_once:
            failed_once.add(key)  # the first delivery of the first status fails and is retried after a backoff
            return httpx.Response(500)
        seen.append((body["draft_ref"], body["status"]))
        return httpx.Response(200)

    d = WebhookDispatcher("http://vakriti.test/webhooks/portal", "secret")
    d.transport = httpx.MockTransport(handler)
    d.BACKOFF = (0.05, 0.05, 0.05)
    for status in ("under_review", "query_raised", "approved"):
        d.emit("application.status_changed", SimpleNamespace(draft_ref="DRF-1", arn="A", status=status,
                                                             service_code="DIC"))
    d.emit("application.status_changed", SimpleNamespace(draft_ref="DRF-2", arn="B", status="approved",
                                                         service_code="DIC"))
    await d.drain()
    await d.drain()
    assert [s for ref, s in seen if ref == "DRF-1"] == ["under_review", "query_raised", "approved"]
    assert ("DRF-2", "approved") in seen and d.failed == 0
    assert seen.index(("DRF-2", "approved")) < seen.index(("DRF-1", "under_review"))  # other drafts not held up
