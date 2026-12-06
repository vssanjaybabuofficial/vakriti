"""Headers, CSRF, cookies, rate limits, chaos, fictional-content guard."""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from portal.main import create_app

from .conftest import BASE, csrf_of, get_csrf, login, make_settings

PORTAL_DIR = Path(__file__).resolve().parent.parent / "portal"


@pytest.mark.parametrize("path", ["/", "/login", "/help", "/track", "/services/DHAS", "/.well-known/jwks.json",
                                  "/does-not-exist"])
async def test_noindex_and_csp_headers(client: httpx.AsyncClient, path: str) -> None:
    r = await client.get(path)
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["x-frame-options"] == "DENY"
    if r.headers["content-type"].startswith("text/html"):
        assert '<meta name="robots" content="noindex, nofollow">' in r.text
        assert 'id="demo-banner"' in r.text


async def test_robots_txt(client: httpx.AsyncClient) -> None:
    r = await client.get("/robots.txt")
    assert "Disallow: /" in r.text


async def test_csrf_enforced(client: httpx.AsyncClient) -> None:
    r = await client.post("/login", data={"mobile": "9000000001", "password": "demo1234"})
    assert r.status_code == 403 and 'id="csrf-error"' in r.text
    r = await client.post("/login", data={"mobile": "9000000001", "password": "demo1234", "csrf_token": "forged"})
    assert r.status_code == 403
    await login(client)
    page = await client.get("/services/DIC/apply")
    r = await client.post("/services/DIC/apply", data={"step": "1", "action": "save", "applicant_name": "X Y"})
    assert r.status_code == 403
    # a token from another browser (different csrf cookie) does not work either
    other_token = csrf_of(page.text)
    async with httpx.AsyncClient(transport=client._transport, base_url=BASE) as other:  # type: ignore[attr-defined]
        await other.get("/login")
        r = await other.post("/login", data={"mobile": "9000000001", "password": "demo1234",
                                             "csrf_token": other_token})
        assert r.status_code == 403


async def test_session_cookie_flags(client: httpx.AsyncClient) -> None:
    token = await get_csrf(client)
    r = await client.post("/login", data={"mobile": "9000000001", "password": "demo1234", "csrf_token": token})
    cookie = r.headers["set-cookie"].lower()
    assert "ps_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "secure" not in cookie  # local env


async def test_secure_cookies_outside_local(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, env="staging", session_secret="s" * 32, client_secret="c" * 32,
                             webhook_secret="w" * 32)
    app = create_app(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://portal.test") as c:
        r = await c.get("/login")
        assert "secure" in r.headers["set-cookie"].lower()
        assert (await c.post("/dev/clock/advance")).status_code == 404  # no dev hooks outside local
    await app.state.portal.close()


def test_dev_secrets_refused_outside_local(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        make_settings(tmp_path, env="prod")


async def test_login_rate_limited(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path, rate_limit_per_min=3))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
        codes = []
        for _ in range(4):
            token = await get_csrf(c)
            r = await c.post("/login", data={"mobile": "9000000009", "password": "x", "csrf_token": token})
            codes.append(r.status_code)
        assert codes == [401, 401, 401, 429]
    await app.state.portal.close()


async def test_chaos_rename_keeps_names_and_labels(client: httpx.AsyncClient) -> None:
    await login(client)
    r = await client.post("/dev/chaos", json={"modes": ["rename"], "rate": 1.0, "seed": 1})
    assert r.json() == {"modes": ["rename"], "rate": 1.0}
    page = await client.get("/services/DHAS/apply")
    assert 'name="beneficiary_name"' in page.text and ">Patient Name</label>" in page.text
    assert 'id="f-beneficiary_name"' not in page.text
    m = re.search(r'<label for="(f-[0-9a-f]{6})">Patient Name</label>', page.text)
    assert m and f'id="{m.group(1)}" name="beneficiary_name"' in page.text
    await client.post("/dev/chaos", json={"modes": []})
    page = await client.get("/services/DHAS/apply")
    assert 'id="f-beneficiary_name"' in page.text


async def test_chaos_error_and_expire(client: httpx.AsyncClient) -> None:
    await login(client)
    await client.post("/dev/chaos", json={"modes": ["error"], "rate": 1.0, "seed": 3})
    r = await client.get("/help")
    assert r.status_code in (500, 503) and 'id="service-error"' in r.text
    assert (await client.get("/dev/chaos")).status_code == 200  # dev hooks are never affected
    await client.post("/dev/chaos", json={"modes": ["expire"], "rate": 1.0})
    from .test_contract import VALID, post_step  # noqa: PLC0415

    page = await client.get("/services/DIC/apply")
    r = await post_step(client, "DIC", page.text, 1, VALID["DIC"][1], draft_ref=None)
    r = await client.get(r.headers["location"])
    assert r.status_code == 440 and 'id="session-expired"' in r.text
    assert (await client.get("/my")).status_code == 303  # logged out
    bad = await client.post("/dev/chaos", json={"modes": ["meteor"]})
    assert bad.status_code == 422


def test_no_real_state_or_government_names() -> None:
    banned = re.compile(r"tamil\s*nadu|kerala|karnataka|maharashtra|cmchis|government of india|"
                        r"emblem|ashoka|national flag|\bTN-", re.IGNORECASE)
    for path in PORTAL_DIR.rglob("*"):
        if path.suffix in {".html", ".py", ".css", ".svg"}:
            text = path.read_text()
            if path.name == "test_security.py":
                continue
            assert not banned.search(text), f"{path} mentions a real place/government"
