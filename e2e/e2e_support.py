"""Helpers for the live suite: an API session per user, the portal as a citizen's browser (httpx + cookies),
SSE parsing, polling, and generated documents (JPEG, PDF, WhatsApp export ZIP)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import random
import re
import secrets
import time
import zipfile
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

PORTAL_REDIRECT = "http://localhost:5173/portal-linked"  # allowed by both the portal and the backend by default
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
DEV_OTP_RE = re.compile(r'id="dev-otp">(\d{6})<')
ARN_RE = re.compile(r'<strong id="arn">(DS-(?:DHAS|DEP|DIC)-2026-\d{5})</strong>')
STATUS_RE = re.compile(r'id="status" data-status="([a-z_]+)"')
STAFF = {"csc_operator": {"email": "op1@demo.local", "csc_id": "CSC-N-001"},
         "district_officer": {"email": "officer.north@demo.local", "district_id": "D-NORTH"},
         "platform_admin": {"email": "admin@demo.local"}}


def wait_for[T](fn: Callable[[], T | None], timeout: float = 30.0, interval: float = 0.4, what: str = "condition") -> T:
    """Poll `fn` until it returns something truthy; AssertionError (with the last value) on timeout."""
    deadline = time.monotonic() + timeout
    last: Any = None
    while time.monotonic() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout:.0f}s waiting for {what}; last value: {last!r}")


def parse_sse(text: str) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    for block in text.strip().split("\n\n"):
        event, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if event:
            out.append((event, data))
    return out


def cards(events: list[tuple[str, Any]], kind: str | None = None) -> list[dict[str, Any]]:
    return [d for e, d in events if e == "card" and (kind is None or d["type"] == kind)]


def reply(events: list[tuple[str, Any]]) -> str:
    done = [d for e, d in events if e == "done"]
    return done[-1]["message"]["text"] if done else ""


def tools(events: list[tuple[str, Any]]) -> list[tuple[str, str]]:
    return [(d["name"], d["status"]) for e, d in events if e == "tool" and d["status"] != "running"]


class ApiSession:
    """One logged-in user on the backend (dev auth)."""

    def __init__(self, base: str, token: str | None, user: dict[str, Any] | None,
                 headers: dict[str, str] | None = None) -> None:
        self.base, self.token, self.user = base, token, user or {}
        h = {"Authorization": f"Bearer {token}"} if token else {}
        self.http = httpx.Client(base_url=base, timeout=90, headers={**h, **(headers or {})})

    @classmethod
    def login(cls, base: str, role: str = "citizen", **body: Any) -> ApiSession:
        defaults = {"citizen": {"phone": "+919000000001", "name": "Murugesan"}, **STAFF}[role]
        r = httpx.post(f"{base}/api/dev/login", json={"role": role, **defaults, **body}, timeout=30)
        assert r.status_code == 200, r.text
        data = r.json()
        return cls(base, data["token"], data["user"])

    @property
    def id(self) -> str:
        return self.user["id"]

    def get(self, path: str, **kw: Any) -> httpx.Response:
        return self.http.get(path, **kw)

    def post(self, path: str, **kw: Any) -> httpx.Response:
        return self.http.post(path, **kw)

    def ok(self, method: str, path: str, **kw: Any) -> Any:
        r = self.http.request(method, path, **kw)
        assert r.status_code == 200, f"{method} {path} -> {r.status_code}: {r.text[:600]}"
        return r.json()

    def say(self, conv_id: str, text: str, key: str | None = None) -> list[tuple[str, Any]]:
        r = self.http.post(f"/api/conversations/{conv_id}/messages",
                           json={"text": text, "idempotency_key": key or secrets.token_hex(8)})
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("text/event-stream"), r.headers
        events = parse_sse(r.text)
        errors = [d for e, d in events if e == "error"]
        assert not errors, errors
        return events

    def consent(self, client_id: str, *purposes: str) -> None:
        for p in purposes:
            self.ok("POST", "/api/consents", json={"client_id": client_id, "purpose": p, "granted": True,
                                                   "language": "en", "text_version": "v1"})

    def case(self, case_id: str) -> dict[str, Any]:
        return self.ok("GET", f"/api/cases/{case_id}")

    def close(self) -> None:
        self.http.close()


# ---------------------------------------------------------------- the portal, as a citizen's browser
class PortalBrowser:
    def __init__(self, base: str) -> None:
        self.base = base
        self.http = httpx.Client(base_url=base, timeout=30, follow_redirects=False)

    @staticmethod
    def csrf(html: str) -> str:
        m = CSRF_RE.search(html)
        assert m, "no csrf token on the page"
        return m.group(1)

    def login(self, mobile: str = "9000000001", password: str = "demo1234",  # noqa: S107 - seeded demo user
              next_url: str = "/my") -> httpx.Response:
        page = self.http.get("/login", params={"next": next_url})
        if page.status_code == 303:  # already logged in (e.g. during the OAuth link): the portal sends us on
            return page
        r = self.http.post("/login", data={"mobile": mobile, "password": password, "next": next_url,
                                           "csrf_token": self.csrf(page.text)})
        assert r.status_code == 303 and r.headers["location"] == "/login/otp", (r.status_code, r.text[:300])
        page = self.http.get("/login/otp")
        m = DEV_OTP_RE.search(page.text)
        assert m, "dev OTP not shown on the page"
        r = self.http.post("/login/otp", data={"otp": m.group(1), "csrf_token": self.csrf(page.text)})
        assert r.status_code == 303, r.text[:300]
        return r

    def authorize(self, authorize_url: str, mobile: str = "9000000001") -> dict[str, str]:
        """Follow the backend's authorize_url: log in (+ dev OTP), allow on the consent page, and capture the
        redirect back to the app ({code, state})."""
        parts = urlsplit(authorize_url)
        path = f"{parts.path}?{parts.query}"
        r = self.http.get(path)
        if r.status_code == 303 and r.headers["location"].startswith("/login"):
            r = self.login(mobile, next_url=path)
            assert r.headers["location"].startswith("/oauth/authorize?"), r.headers["location"]
            r = self.http.get(r.headers["location"])
        assert r.status_code == 200, (r.status_code, r.text[:400])
        assert "prepare DRAFT applications" in r.text  # the contract's consent text
        params = {k: v[0] for k, v in parse_qs(parts.query).items()}
        r = self.http.post("/oauth/authorize", data={**params, "decision": "allow", "csrf_token": self.csrf(r.text)})
        assert r.status_code == 303, r.text[:400]
        loc = urlsplit(r.headers["location"])
        assert f"{loc.scheme}://{loc.netloc}{loc.path}" == params["redirect_uri"]
        q = {k: v[0] for k, v in parse_qs(loc.query).items()}
        assert "code" in q, q
        return q

    def submit(self, ref: str) -> str:
        """Declaration + OTP on /submit/{ref}; returns the ARN."""
        page = self.http.get(f"/submit/{ref}")
        assert page.status_code == 200, (page.status_code, page.text[:400])
        r = self.http.post(f"/submit/{ref}", data={"declaration": "yes", "csrf_token": self.csrf(page.text)})
        assert r.status_code == 200, r.text[:400]
        otp = DEV_OTP_RE.search(r.text)
        assert otp, "submit OTP not shown"
        r = self.http.post(f"/submit/{ref}/verify", data={"otp": otp.group(1), "csrf_token": self.csrf(r.text)})
        assert r.status_code == 200, r.text[:400]
        m = ARN_RE.search(r.text)
        assert m, r.text[:600]
        return m.group(1)

    def pay(self, ref: str) -> None:
        page = self.http.get(f"/pay/{ref}")
        assert page.status_code == 200, page.text[:300]
        r = self.http.post(f"/pay/{ref}", data={"method": "upi", "csrf_token": self.csrf(page.text)})
        assert r.status_code == 303, r.text[:300]

    def status(self, arn: str) -> str:
        r = self.http.get("/track", params={"arn": arn})
        m = STATUS_RE.search(r.text)
        assert m, r.text[:400]
        return m.group(1)

    def respond(self, ref: str, text: str) -> None:
        page = self.http.get(f"/my/applications/{ref}")
        assert 'id="query-text"' in page.text, page.text[:400]
        r = self.http.post(f"/my/applications/{ref}/respond",
                           data={"query_response": text, "csrf_token": self.csrf(page.text)})
        assert r.status_code == 303, r.text[:300]

    def advance(self, days: float) -> dict[str, Any]:
        r = self.http.post("/dev/clock/advance", params={"days": days})
        assert r.status_code == 200, r.text
        return r.json()

    def close(self) -> None:
        self.http.close()


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def portal_tokens(portal: str, client_secret: str, mobile: str = "9000000002") -> dict[str, Any]:
    """A third-party view of the OAuth client: our own authorization-code + PKCE grant for the citizen."""
    verifier, challenge = pkce()
    url = f"{portal}/oauth/authorize?" + urlencode({
        "response_type": "code", "client_id": "vakriti-assistant", "redirect_uri": PORTAL_REDIRECT,
        "scope": "draft:write status:read", "state": "e2e", "code_challenge": challenge,
        "code_challenge_method": "S256"})
    browser = PortalBrowser(portal)
    try:
        code = browser.authorize(url, mobile=mobile)["code"]
    finally:
        browser.close()
    r = httpx.post(f"{portal}/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": PORTAL_REDIRECT,
        "client_id": "vakriti-assistant", "client_secret": client_secret, "code_verifier": verifier}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- generated files
def jpeg(seed: int | str, size: tuple[int, int] = (640, 420)) -> bytes:
    """A distinct photo-like JPEG (random blocks, so neither sha256 nor the perceptual hash matches another test's
    upload: the duplicate-document check would otherwise flag it)."""
    from PIL import Image, ImageDraw

    rng = random.Random(f"jpeg-{seed}")
    img = Image.new("RGB", size, (rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    draw = ImageDraw.Draw(img)
    for _ in range(40):
        x0, y0 = rng.randrange(size[0]), rng.randrange(size[1])
        draw.rectangle([x0, y0, x0 + rng.randrange(20, 260), y0 + rng.randrange(20, 200)],
                       fill=(rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    data = buf.getvalue()
    assert len(data) <= 200 * 1024
    return data


def pdf(lines: list[str]) -> bytes:
    """A one-page text PDF (Helvetica) built with pikepdf, so pypdfium2 can read the text back."""
    import pikepdf
    from pikepdf import Array, Dictionary, Name

    doc = pikepdf.new()
    font = doc.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    ops = ["BT", "/F1 11 Tf", "14 TL", "50 780 Td"]
    for ln in lines:
        ops.append("(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*")
    ops.append("ET")
    page = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 595, 842]),
                      Contents=pikepdf.Stream(doc, "\n".join(ops).encode("latin-1")),
                      Resources=Dictionary(Font=Dictionary(F1=font)))
    doc.pages.append(pikepdf.Page(page))
    buf = io.BytesIO()
    doc.save(buf)
    data = buf.getvalue()
    assert len(data) <= 200 * 1024
    return data


def whatsapp_export(chat: str, media: dict[str, bytes], chat_name: str = "WhatsApp Chat with Client.txt") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(chat_name, chat)
        for name, data in media.items():
            zf.writestr(name, data)
    return buf.getvalue()


def unique_phone() -> str:
    """+91 9xxxxxxxxx, unique per call (fresh citizens for tests that block or rate-limit an account)."""
    return "+919" + f"{secrets.randbelow(10**9):09d}"
