"""Citizen login (mobile + password, then OTP), registration, logout, profile."""

from __future__ import annotations

import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from .. import otp as otps
from ..models import User, WebSession, utcnow
from ..security import hash_password, verify_password
from ..web import (
    DB,
    Citizen,
    CsrfForm,
    OptionalViewer,
    State,
    check_rate,
    end_session,
    form_str,
    load_session,
    render,
    start_session,
)

router = APIRouter()

MAX_PASSWORD_FAILURES = 5
LOCKOUT = timedelta(minutes=15)
MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
_DUMMY_HASH = "scrypt$32768$8$1$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


def safe_next(value: str | None) -> str:
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/my"


def _mask(mobile: str) -> str:
    return "XXXXXX" + mobile[-4:]


def _locked_message(user: User) -> str:
    return "Your account is locked for 15 minutes after too many wrong attempts. Please try again later."


@router.get("/login", response_class=HTMLResponse)
async def login_form(request: Request, viewer: OptionalViewer, next: str = "", registered: str = "",
                     mobile: str = "") -> Response:
    if viewer and not viewer.is_delegate:
        return RedirectResponse(safe_next(next), status_code=303)
    return render(request, "login.html", {"next": safe_next(next), "registered": bool(registered), "mobile": mobile})


@router.post("/login", response_class=HTMLResponse)
async def login_submit(request: Request, db: DB, state: State, form: CsrfForm) -> Response:
    check_rate(request, "login")
    mobile = form_str(form, "mobile").replace(" ", "")
    password = form.get("password")
    password = password if isinstance(password, str) else ""
    next_url = safe_next(form_str(form, "next"))

    def fail(message: str, status: int = 401) -> HTMLResponse:
        return render(request, "login.html", {"next": next_url, "mobile": mobile, "error": message}, status=status)

    user = await db.scalar(select(User).where(User.mobile == mobile)) if MOBILE_RE.match(mobile) else None
    if user is not None and user.locked_until and user.locked_until > utcnow():
        return fail(_locked_message(user), 423)
    if user is None:
        verify_password(password, _DUMMY_HASH)  # same work either way
        return fail("Wrong mobile number or password.")
    if not verify_password(password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= MAX_PASSWORD_FAILURES:
            user.failed_logins = 0
            user.locked_until = utcnow() + LOCKOUT
            await db.commit()
            return fail(_locked_message(user), 423)
        await db.commit()
        left = MAX_PASSWORD_FAILURES - user.failed_logins
        return fail(f"Wrong mobile number or password. {left} attempt{'s' if left != 1 else ''} left.")

    user.failed_logins = 0
    user.locked_until = None
    response = RedirectResponse("/login/otp", status_code=303)
    await end_session(request, db, None)
    sess = await start_session(db, state, response, user_id=user.id, kind="citizen", stage="otp",
                               next_url=next_url, minutes=10)
    await db.commit()
    await otps.issue(db, state, user.id, "login", sess.id)
    return response


async def _pending(request: Request, db: DB) -> tuple[WebSession, User] | None:
    sess = await load_session(request, db)
    if sess is None or sess.stage != "otp" or sess.kind != "citizen":
        return None
    user = await db.get(User, sess.user_id)
    return (sess, user) if user else None


async def _otp_page(request: Request, db: DB, sess: WebSession, user: User, *, error: str = "",
                    info: str = "", status: int = 200) -> HTMLResponse:
    otp = await otps.current(db, user.id, "login", sess.id)
    return render(request, "login_otp.html", {
        "masked": _mask(user.mobile), "dev_code": otp.dev_code if otp else None, "error": error, "info": info,
    }, status=status)


@router.get("/login/otp", response_class=HTMLResponse)
async def login_otp_form(request: Request, db: DB) -> Response:
    pending = await _pending(request, db)
    if pending is None:
        return RedirectResponse("/login", status_code=303)
    return await _otp_page(request, db, *pending)


@router.post("/login/otp", response_class=HTMLResponse)
async def login_otp_submit(request: Request, db: DB, state: State, form: CsrfForm) -> Response:
    check_rate(request, "otp")
    pending = await _pending(request, db)
    if pending is None:
        return RedirectResponse("/login", status_code=303)
    sess, user = pending
    if user.locked_until and user.locked_until > utcnow():
        return render(request, "login.html", {"next": "/my", "error": _locked_message(user)}, status=423)
    result = await otps.verify(db, user, "login", sess.id, form_str(form, "otp"))
    if result is otps.OtpResult.WRONG:
        return await _otp_page(request, db, sess, user, error="Wrong OTP. Please check and try again.", status=401)
    if result is otps.OtpResult.EXPIRED:
        return await _otp_page(request, db, sess, user, error="This OTP has expired. Tap Resend OTP.", status=401)
    if result is otps.OtpResult.LOCKED:
        response = render(request, "login.html", {"next": "/my", "error": "Too many wrong OTPs. "
                                                  + _locked_message(user)}, status=423)
        await end_session(request, db, response)
        return response
    next_url = sess.next_url or "/my"
    response = RedirectResponse(next_url, status_code=303)
    await end_session(request, db, None)  # rotate the session id after login
    await start_session(db, state, response, user_id=user.id, kind="citizen", stage="active")
    await db.commit()
    return response


@router.post("/login/otp/resend", response_class=HTMLResponse)
async def login_otp_resend(request: Request, db: DB, state: State, form: CsrfForm) -> Response:
    check_rate(request, "otp")
    pending = await _pending(request, db)
    if pending is None:
        return RedirectResponse("/login", status_code=303)
    sess, user = pending
    await otps.issue(db, state, user.id, "login", sess.id)
    return await _otp_page(request, db, sess, user, info="A new OTP has been sent.")


@router.get("/register", response_class=HTMLResponse)
async def register_form(request: Request, viewer: OptionalViewer) -> HTMLResponse:
    return render(request, "register.html", {"values": {}})


@router.post("/register", response_class=HTMLResponse)
async def register_submit(request: Request, db: DB, form: CsrfForm) -> Response:
    check_rate(request, "register")
    name = form_str(form, "name")
    mobile = form_str(form, "mobile").replace(" ", "")
    password = form.get("password")
    password = password if isinstance(password, str) else ""
    confirm = form.get("confirm_password")
    confirm = confirm if isinstance(confirm, str) else ""
    errors: dict[str, str] = {}
    if not 2 <= len(name) <= 100:
        errors["name"] = "Full Name: please fill this in."
    if not MOBILE_RE.match(mobile):
        errors["mobile"] = "Mobile Number: enter 10 digits starting with 6, 7, 8 or 9."
    if len(password) < 8 or password.isdigit() or password.isalpha():
        errors["password"] = "Password: use at least 8 characters with letters and numbers."  # noqa: S105
    elif password != confirm:
        errors["confirm_password"] = "Confirm Password: the two passwords do not match."  # noqa: S105
    if not errors and await db.scalar(select(User).where(User.mobile == mobile)):
        errors["mobile"] = "Mobile Number: this number is already registered. Log in instead."
    if errors:
        return render(request, "register.html", {"values": {"name": name, "mobile": mobile}, "errors": errors},
                      status=422)
    db.add(User(id="U-" + secrets.token_hex(6).upper(), mobile=mobile, name=name,
                password_hash=hash_password(password)))
    await db.commit()
    return RedirectResponse(f"/login?registered=1&mobile={mobile}", status_code=303)


@router.get("/logout")
@router.post("/logout")
async def logout(request: Request, db: DB) -> Response:
    response = RedirectResponse("/?logged_out=1", status_code=303)
    await end_session(request, db, response)
    return response


@router.get("/profile", response_class=HTMLResponse)
async def profile(request: Request, viewer: Citizen) -> HTMLResponse:
    return render(request, "profile.html", {"user": viewer.user})


@router.post("/profile", response_class=HTMLResponse)
async def profile_update(request: Request, db: DB, viewer: Citizen, form: CsrfForm) -> HTMLResponse:
    user = await db.get(User, viewer.user.id)
    assert user is not None
    name = form_str(form, "name")
    current = form.get("current_password")
    new = form.get("new_password")
    errors: list[str] = []
    if not 2 <= len(name) <= 100:
        errors.append("Full Name: please fill this in.")
    if isinstance(new, str) and new:
        if not isinstance(current, str) or not verify_password(current, user.password_hash):
            errors.append("Current Password: this is not your current password.")
        elif len(new) < 8 or new.isdigit() or new.isalpha():
            errors.append("New Password: use at least 8 characters with letters and numbers.")
    if errors:
        return render(request, "profile.html", {"user": user, "error": " ".join(errors)}, status=422)
    user.name = name
    if isinstance(new, str) and new:
        user.password_hash = hash_password(new)
    await db.commit()
    return render(request, "profile.html", {"user": user, "saved": True})
