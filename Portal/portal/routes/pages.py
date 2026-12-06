"""Public pages: home, service information, help, track."""

from __future__ import annotations

import re

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select

from ..forms import SERVICES
from ..lifecycle import refresh
from ..models import Application
from ..web import DB, OptionalViewer, PageError, State, render

router = APIRouter()

ANNOUNCEMENTS = [
    ("1 Dec 2026", "Demo Income & Community Certificate: the fee is now paid online at the end of the form."),
    ("20 Nov 2026", "Lakeside Heart Centre is now an empanelled hospital for the Demo Health Assurance Scheme."),
    ("5 Nov 2026", "You can now save any application as a draft and finish it later from My applications."),
]
ARN_RE = re.compile(r"^DS-(DHAS|DEP|DIC)-\d{4}-\d{5}$")


@router.get("/", response_class=HTMLResponse)
async def home(request: Request, viewer: OptionalViewer) -> HTMLResponse:
    return render(request, "home.html", {"announcements": ANNOUNCEMENTS})


@router.get("/services/{code}", response_class=HTMLResponse)
async def service_info(request: Request, code: str, viewer: OptionalViewer) -> HTMLResponse:
    service = SERVICES.get(code.upper())
    if service is None:
        raise PageError(404, "Service not found", "There is no service with that code.", "page-error")
    return render(request, "service.html", {"service": service})


@router.get("/help", response_class=HTMLResponse)
async def help_page(request: Request, viewer: OptionalViewer) -> HTMLResponse:
    return render(request, "help.html")


@router.get("/track", response_class=HTMLResponse)
async def track(request: Request, db: DB, state: State, viewer: OptionalViewer, arn: str = "") -> HTMLResponse:
    arn = arn.strip().upper()
    if not arn:
        return render(request, "track.html", {"arn": "", "app": None})
    if not ARN_RE.match(arn):
        error = "Enter the ARN exactly as shown, for example DS-DIC-2026-01234."
        return render(request, "track.html", {"arn": arn, "app": None, "error": error}, status=422)
    app = await db.scalar(select(Application).where(Application.arn == arn))
    if app is None:
        return render(request, "track.html", {"arn": arn, "app": None,
                                              "error": f"No application found with ARN {arn}."}, status=404)
    await refresh(db, state, [app])
    is_owner = bool(viewer and viewer.user.id == app.owner_id)
    return render(request, "track.html", {"arn": arn, "app": app, "service": SERVICES[app.service_code],
                                          "is_owner": is_owner})
