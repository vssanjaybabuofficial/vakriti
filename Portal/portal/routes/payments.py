"""Fake payment and final submission (declaration + OTP -> ARN). Citizen sessions only."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from .. import otp as otps
from ..forms import ARN_YEAR, SERVICES, missing_items
from ..lifecycle import clock_day
from ..models import Application, utcnow
from ..web import DB, Citizen, CsrfForm, PageError, State, check_rate, end_session, form_str, render
from .apply import owned_app

router = APIRouter()


def _ensure_draft(app: Application) -> None:
    if app.state != "draft":
        raise PageError(409, "Already submitted", f"This application was already submitted. ARN: {app.arn}.",
                        "already-submitted")


def _ensure_complete(app: Application) -> None:
    service = SERVICES[app.service_code]
    missing = missing_items(service, app.data, app.files)
    if missing:
        labels = ", ".join(label for _, label in missing)
        raise PageError(409, "Application incomplete", f"Please complete these items first: {labels}.")


@router.get("/pay/{draft_ref}", response_class=HTMLResponse)
async def pay_page(request: Request, draft_ref: str, db: DB, viewer: Citizen) -> Response:
    app = await owned_app(db, viewer, draft_ref)
    _ensure_draft(app)
    _ensure_complete(app)
    return render(request, "pay.html", {"app": app, "service": SERVICES[app.service_code]})


@router.post("/pay/{draft_ref}", response_class=HTMLResponse)
async def pay_confirm(request: Request, draft_ref: str, db: DB, viewer: Citizen, form: CsrfForm) -> Response:
    app = await owned_app(db, viewer, draft_ref)
    _ensure_draft(app)
    _ensure_complete(app)
    if app.fee_paid:
        return RedirectResponse(f"/submit/{app.draft_ref}", status_code=303)
    method = form_str(form, "method")
    if method not in ("upi", "card", "netbanking"):
        return render(request, "pay.html", {"app": app, "service": SERVICES[app.service_code],
                                            "error": "Payment Method: choose one option."}, status=422)
    app.fee_paid = True
    app.payment_ref = "PAY-" + secrets.token_hex(5).upper()
    app.updated_at = utcnow()
    await db.commit()
    return RedirectResponse(f"/submit/{app.draft_ref}?paid=1", status_code=303)


def _fee_block(app: Application) -> None:
    if app.fee_amount > 0 and not app.fee_paid:
        raise PageError(402, "Payment needed", f"Please pay the fee of ₹{app.fee_amount} before you submit.",
                        "fee-required")


@router.get("/submit/{draft_ref}", response_class=HTMLResponse)
async def submit_page(request: Request, draft_ref: str, db: DB, viewer: Citizen, paid: int = 0) -> Response:
    app = await owned_app(db, viewer, draft_ref)
    if app.state != "draft":
        return RedirectResponse(f"/my/applications/{app.draft_ref}", status_code=303)
    _ensure_complete(app)
    _fee_block(app)
    return render(request, "submit.html", {"app": app, "service": SERVICES[app.service_code], "stage": "declare",
                                           "paid": bool(paid)})


@router.post("/submit/{draft_ref}", response_class=HTMLResponse)
async def submit_declare(request: Request, draft_ref: str, db: DB, state: State, viewer: Citizen,
                         form: CsrfForm) -> Response:
    check_rate(request, "otp")
    app = await owned_app(db, viewer, draft_ref)
    _ensure_draft(app)
    _ensure_complete(app)
    _fee_block(app)
    service = SERVICES[app.service_code]
    if form_str(form, "declaration") != "yes":
        return render(request, "submit.html", {
            "app": app, "service": service, "stage": "declare",
            "error": "Declaration: please tick the box to confirm the details are true.",
        }, status=422)
    code = await otps.issue(db, state, viewer.user.id, "submit", app.draft_ref)
    return render(request, "submit.html", {
        "app": app, "service": service, "stage": "otp", "masked": "XXXXXX" + viewer.user.mobile[-4:],
        "dev_code": code if state.settings.dev_otp else None,
    })


async def _new_arn(db: DB, code: str) -> str:
    while True:
        arn = f"DS-{code}-{ARN_YEAR}-{secrets.randbelow(90000) + 10000:05d}"
        if not await db.scalar(select(Application.id).where(Application.arn == arn)):
            return arn


@router.post("/submit/{draft_ref}/verify", response_class=HTMLResponse)
async def submit_verify(request: Request, draft_ref: str, db: DB, state: State, viewer: Citizen,
                        form: CsrfForm) -> Response:
    check_rate(request, "otp")
    app = await owned_app(db, viewer, draft_ref)
    _ensure_draft(app)
    _ensure_complete(app)
    _fee_block(app)
    service = SERVICES[app.service_code]
    result = await otps.verify(db, viewer.user, "submit", app.draft_ref, form_str(form, "otp"))
    if result is not otps.OtpResult.OK:
        if result is otps.OtpResult.LOCKED:
            response = render(request, "login.html", {
                "next": "/my", "error": "Too many wrong OTPs. Your account is locked for 15 minutes.",
            }, status=423)
            await end_session(request, db, response)
            return response
        current = await otps.current(db, viewer.user.id, "submit", app.draft_ref)
        message = "Wrong OTP. Please check and try again." if result is otps.OtpResult.WRONG else \
            "This OTP has expired. Go back and send a new OTP."
        return render(request, "submit.html", {
            "app": app, "service": service, "stage": "otp" if current else "declare", "error": message,
            "masked": "XXXXXX" + viewer.user.mobile[-4:], "dev_code": current.dev_code if current else None,
        }, status=401)

    app.arn = await _new_arn(db, app.service_code)
    app.state = "submitted"
    app.status = "submitted"
    now_day = await clock_day(db)
    app.submitted_day = now_day
    app.submitted_at = utcnow()
    app.updated_at = utcnow()
    app.status_history = [{"status": "submitted", "at": utcnow().isoformat(timespec="seconds"),
                           "day": round(now_day, 3)}]
    await db.commit()
    state.webhooks.emit("application.submitted", app)
    return render(request, "submitted.html", {"app": app, "service": service})
