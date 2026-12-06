"""Demo State e-Services: a FICTIONAL services portal for testing the Vakriti assistant.

Import is side-effect free: `app` is built from settings, and the DB is initialised in the
lifespan (or lazily on the first request when mounted in-process without a lifespan).
Run: uvicorn portal.main:app --port 8090
"""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException as FastAPIHTTPException
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .routes import api, apply, auth, delegate, dev, oauth, pages, payments
from .security import CSRF_COOKIE
from .settings import Settings, get_settings
from .state import PortalState
from .web import LoginRequired, PageError, error_page, get_state, render, set_cookie

STATIC_DIR = Path(__file__).parent / "static"
MAX_BODY = 3 * 1024 * 1024  # whole request; each file is separately limited to 200 KB
API_PREFIXES = ("/api/", "/oauth/token", "/oauth/revoke", "/delegate/session", "/.well-known/", "/dev/", "/healthz")
NO_CHAOS_PREFIXES = ("/static/", *API_PREFIXES)


def _csp(request: Request) -> str:
    form_action = ["'self'", *getattr(request.state, "form_action_extra", [])]
    return (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; font-src 'self'; "
        "connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; "
        f"form-action {' '.join(form_action)}"
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    state = PortalState(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await state.ensure_ready()
        yield
        await state.close()

    app = FastAPI(
        title="Demo State e-Services (fictional demo portal)",
        lifespan=lifespan,
        docs_url="/dev/docs" if settings.is_local else None,
        redoc_url=None,
        openapi_url="/dev/openapi.json" if settings.is_local else None,
    )
    app.state.portal = state

    @app.middleware("http")
    async def portal_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY:
            return Response("Request too large", status_code=413)
        new_csrf = None
        if not request.cookies.get(CSRF_COOKIE):
            new_csrf = secrets.token_urlsafe(24)
            request.state.csrf_cookie = new_csrf

        response: Response | None = None
        path = request.url.path
        chaos = state.chaos
        if settings.is_local and chaos.modes and not path.startswith(NO_CHAOS_PREFIXES):
            chaos.stats["pages"] += 1
            if chaos.roll("slow"):
                chaos.stats["slow"] += 1
                await asyncio.sleep(chaos.rng.uniform(1, 4))
            if chaos.roll("error"):
                chaos.stats["error"] += 1
                code = chaos.rng.choice([500, 503])
                response = render(
                    request, "error.html",
                    {"title": "Service unavailable", "message": f"Error {code}. Please try again in a moment.",
                     "element_id": "service-error"},
                    status=code,
                )
        if response is None:
            response = await call_next(request)

        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Content-Security-Policy"] = _csp(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if settings.secure_cookies:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if new_csrf:
            set_cookie(response, state, CSRF_COOKIE, new_csrf)
        return response

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired) -> Response:
        return RedirectResponse("/login?next=" + quote(exc.next_url, safe=""), status_code=303)

    @app.exception_handler(PageError)
    async def _page_error(request: Request, exc: PageError) -> Response:
        return error_page(request, exc)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> Response:
        if request.url.path.startswith(API_PREFIXES) or request.url.path.startswith("/oauth/"):
            detail = exc.detail
            if not isinstance(detail, dict):
                detail = {"code": "http_error", "message": str(detail)}
            return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=exc.headers)
        message = exc.detail if isinstance(exc.detail, str) else "Something went wrong."
        if exc.status_code == 404:
            message = "We could not find that page. Check the address, or go back to the home page."
        return error_page(request, PageError(exc.status_code, "Page not found" if exc.status_code == 404
                                             else "Something went wrong", message, "page-error"))

    app.add_exception_handler(FastAPIHTTPException, _http_error)  # type: ignore[arg-type]

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    for module in (pages, auth, apply, payments, oauth, delegate, api):
        app.include_router(module.router)
    if settings.is_local:
        app.include_router(dev.router)

    @app.get("/robots.txt", include_in_schema=False)
    async def robots() -> Response:
        return Response("User-agent: *\nDisallow: /\n", media_type="text/plain")

    @app.get("/healthz", include_in_schema=False)
    async def healthz(request: Request) -> dict[str, str]:
        await get_state(request).ensure_ready()
        return {"status": "ok", "service": "demo-portal"}

    return app


app = create_app()
