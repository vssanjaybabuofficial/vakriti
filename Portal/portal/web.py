"""Shared web plumbing: DB dependency, sessions, CSRF, rendering, errors."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import FormData

from .forms import PACKAGES, SERVICES
from .lifecycle import STATUS_LABELS
from .models import User, WebSession, utcnow
from .security import CSRF_COOKIE, SESSION_COOKIE, csrf_token_for, csrf_valid, new_token, sha256_hex
from .state import PortalState

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
TEMPLATES.env.globals.update(services=SERVICES, status_labels=STATUS_LABELS, packages=PACKAGES)


def inr(amount: int | str | None) -> str:
    """Indian digit grouping: 120000 -> 1,20,000."""
    try:
        n = int(amount or 0)
    except (TypeError, ValueError):
        return str(amount)
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return ("-" if n < 0 else "") + s


TEMPLATES.env.filters["inr"] = inr


def nice_date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y")
    except (TypeError, ValueError):
        return str(iso)


TEMPLATES.env.filters["nice_date"] = nice_date


# ---- errors rendered as pages ----------------------------------------------------------------
class LoginRequired(Exception):
    def __init__(self, next_url: str) -> None:
        self.next_url = next_url


class PageError(Exception):
    def __init__(self, status: int, title: str, message: str, element_id: str = "form-error") -> None:
        self.status = status
        self.title = title
        self.message = message
        self.element_id = element_id


class DelegateForbidden(PageError):
    def __init__(self) -> None:
        super().__init__(
            403,
            "Not allowed in an assistant session",
            "The assistant can only prepare drafts. Only you can pay, submit, respond to queries "
            "or change your profile. Log in yourself to do this.",
            "delegate-forbidden",
        )


def api_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


# ---- state / db ------------------------------------------------------------------------------
def get_state(request: Request) -> PortalState:
    return request.app.state.portal


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    state = get_state(request)
    await state.ensure_ready()
    async with state.sessionmaker() as db:
        yield db


DB = Annotated[AsyncSession, Depends(get_db)]
State = Annotated[PortalState, Depends(get_state)]


# ---- sessions --------------------------------------------------------------------------------
@dataclass
class Viewer:
    session: WebSession
    user: User

    @property
    def is_delegate(self) -> bool:
        return self.session.kind == "delegate"


async def load_session(request: Request, db: AsyncSession) -> WebSession | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    sess = await db.get(WebSession, sha256_hex(raw))
    if sess is None:
        return None
    if sess.expires_at < utcnow():
        await db.delete(sess)
        await db.commit()
        return None
    return sess


async def optional_viewer(request: Request, db: DB) -> Viewer | None:
    sess = await load_session(request, db)
    if sess is None or sess.stage != "active":
        request.state.viewer = None
        return None
    user = await db.get(User, sess.user_id)
    if user is None:
        return None
    viewer = Viewer(sess, user)
    request.state.viewer = viewer
    return viewer


def _next_url(request: Request) -> str:
    path = request.url.path
    if request.url.query:
        path += "?" + request.url.query
    return path


async def require_viewer(request: Request, viewer: Annotated[Viewer | None, Depends(optional_viewer)]) -> Viewer:
    if viewer is None:
        raise LoginRequired(_next_url(request) if request.method == "GET" else "/my")
    return viewer


async def require_citizen(viewer: Annotated[Viewer, Depends(require_viewer)]) -> Viewer:
    if viewer.is_delegate:
        raise DelegateForbidden()
    return viewer


OptionalViewer = Annotated[Viewer | None, Depends(optional_viewer)]
AnyViewer = Annotated[Viewer, Depends(require_viewer)]
Citizen = Annotated[Viewer, Depends(require_citizen)]


async def start_session(
    db: AsyncSession, state: PortalState, response: Response, *, user_id: str, kind: str, stage: str,
    grant_id: str | None = None, next_url: str | None = None, minutes: int | None = None,
) -> WebSession:
    raw = new_token()
    ttl = minutes or state.settings.session_ttl_minutes
    sess = WebSession(
        id=sha256_hex(raw), user_id=user_id, kind=kind, stage=stage, grant_id=grant_id, next_url=next_url,
        expires_at=utcnow() + timedelta(minutes=ttl),
    )
    db.add(sess)
    set_cookie(response, state, SESSION_COOKIE, raw, max_age=ttl * 60)
    return sess


async def end_session(request: Request, db: AsyncSession, response: Response | None) -> None:
    """Delete the current session. Pass response=None when a new session cookie will be set instead."""
    raw = request.cookies.get(SESSION_COOKIE)
    if raw:
        await db.execute(delete(WebSession).where(WebSession.id == sha256_hex(raw)))
        await db.commit()
    if response is not None:
        response.delete_cookie(SESSION_COOKIE, path="/")


def set_cookie(response: Response, state: PortalState, name: str, value: str, max_age: int | None = None) -> None:
    response.set_cookie(
        name, value, max_age=max_age, path="/", httponly=True, samesite="lax", secure=state.settings.secure_cookies
    )


# ---- CSRF ------------------------------------------------------------------------------------
def csrf_cookie_value(request: Request) -> str:
    """The middleware guarantees a CSRF cookie value for every request (new or existing)."""
    value = getattr(request.state, "csrf_cookie", None) or request.cookies.get(CSRF_COOKIE)
    if not value:
        value = secrets.token_urlsafe(24)
        request.state.csrf_cookie = value
    return value


def csrf_token(request: Request) -> str:
    return csrf_token_for(get_state(request).settings.session_secret, csrf_cookie_value(request))


async def csrf_form(request: Request) -> FormData:
    form = await request.form(max_files=12, max_fields=80)
    submitted = form.get("csrf_token")
    if not csrf_valid(
        get_state(request).settings.session_secret,
        request.cookies.get(CSRF_COOKIE),
        submitted if isinstance(submitted, str) else None,
    ):
        raise PageError(
            403, "Form expired", "This form has expired or was not sent from this site. Go back, reload the page "
            "and try again.", "csrf-error",
        )
    return form


CsrfForm = Annotated[FormData, Depends(csrf_form)]


def form_str(form: FormData, key: str) -> str:
    value = form.get(key)
    return value.strip() if isinstance(value, str) else ""


# ---- rate limiting ---------------------------------------------------------------------------
def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_rate(request: Request, bucket: str) -> None:
    if not get_state(request).limiter.allow(f"{bucket}:{client_ip(request)}"):
        raise PageError(429, "Too many attempts",
                        "Too many attempts from your connection. Wait a minute and try again.")


# ---- rendering -------------------------------------------------------------------------------
def field_id(request: Request, name: str) -> str:
    """id for an input. Chaos 'rename' randomises ids (labels and `name` stay stable)."""
    state = get_state(request)
    if state.settings.is_local and "rename" in state.chaos.modes:
        state.chaos.stats["rename"] += 1
        return f"f-{secrets.token_hex(3)}"
    return f"f-{name}"


def render(request: Request, template: str, ctx: dict[str, Any] | None = None, status: int = 200) -> HTMLResponse:
    state = get_state(request)
    viewer: Viewer | None = getattr(request.state, "viewer", None)
    context = {
        "request": request,
        "viewer": viewer,
        "is_delegate": bool(viewer and viewer.is_delegate),
        "csrf_token": csrf_token(request),
        "settings": state.settings,
        "fid": lambda name: field_id(request, name),
        "login_url": "/login?next=" + quote(_next_url(request), safe=""),
    }
    context.update(ctx or {})
    response = TEMPLATES.TemplateResponse(request, template, context, status_code=status)
    response.headers["Cache-Control"] = "no-store"
    return response


def error_page(request: Request, exc: PageError) -> HTMLResponse:
    return render(
        request, "error.html",
        {"title": exc.title, "message": exc.message, "element_id": exc.element_id},
        status=exc.status,
    )
