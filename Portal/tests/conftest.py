from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest

from portal.main import create_app
from portal.settings import Settings

BASE = "http://portal.test"
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
DEV_OTP_RE = re.compile(r'id="dev-otp">(\d{6})<')

PDF = b"%PDF-1.4\n" + b"0" * 1024
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 512
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 512


@dataclass
class Receiver:
    """Test webhook receiver (an httpx MockTransport)."""

    requests: list[httpx.Request] = field(default_factory=list)
    status: int = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "env": "local",
        "base_url": BASE,
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'portal.db'}",
        "upload_dir": str(tmp_path / "uploads"),
        "jwt_key_file": str(tmp_path / "keys" / "jwt.pem"),
        "vakriti_webhook_url": "http://vakriti.test/webhooks/portal",
        "rate_limit_per_min": 1000,
        "dev_otp": True,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
async def app(settings: Settings):  # type: ignore[no-untyped-def]
    application = create_app(settings)
    state = application.state.portal
    await state.ensure_ready()
    yield application
    await state.close()


@pytest.fixture
def receiver(app) -> Receiver:  # type: ignore[no-untyped-def]
    rec = Receiver()
    app.state.portal.webhooks.transport = httpx.MockTransport(rec.handler)
    app.state.portal.webhooks.BACKOFF = (0.0, 0.0, 0.0)
    return rec


@pytest.fixture
async def client(app, receiver) -> AsyncIterator[httpx.AsyncClient]:  # type: ignore[no-untyped-def]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE, follow_redirects=False) as c:
        yield c


def csrf_of(html: str) -> str:
    m = CSRF_RE.search(html)
    assert m, "no csrf token on page"
    return m.group(1)


async def get_csrf(client: httpx.AsyncClient, path: str = "/login") -> str:
    r = await client.get(path)
    return csrf_of(r.text)


async def login(client: httpx.AsyncClient, mobile: str = "9000000001", password: str = "demo1234",  # noqa: S107
                next_url: str = "/my") -> httpx.Response:
    token = await get_csrf(client, "/login")
    r = await client.post("/login", data={"mobile": mobile, "password": password, "next": next_url,
                                          "csrf_token": token})
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "/login/otp"
    page = await client.get("/login/otp")
    m = DEV_OTP_RE.search(page.text)
    assert m, "dev OTP not shown"
    r = await client.post("/login/otp", data={"otp": m.group(1), "csrf_token": csrf_of(page.text)})
    assert r.status_code == 303, r.text
    return r
