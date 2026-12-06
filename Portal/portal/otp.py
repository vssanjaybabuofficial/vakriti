"""One-time passwords (login and submit). Codes are stored hashed; the plain code is kept only
when PORTAL_DEV_OTP is on (shown on screen in #dev-otp; there is no SMS gateway in this demo)."""

from __future__ import annotations

import hmac
from datetime import timedelta
from enum import StrEnum

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Otp, User, utcnow
from .security import new_otp, sha256_hex
from .state import PortalState

OTP_TTL = timedelta(minutes=5)
MAX_OTP_ATTEMPTS = 3
LOCKOUT = timedelta(minutes=15)


class OtpResult(StrEnum):
    OK = "ok"
    WRONG = "wrong"
    LOCKED = "locked"
    EXPIRED = "expired"


async def issue(db: AsyncSession, state: PortalState, user_id: str, purpose: str, ref: str) -> str:
    await db.execute(
        update(Otp).where(Otp.user_id == user_id, Otp.purpose == purpose, Otp.ref == ref, Otp.consumed.is_(False))
        .values(consumed=True)
    )
    code = new_otp()
    db.add(Otp(
        user_id=user_id, purpose=purpose, ref=ref, code_hash=sha256_hex(f"{ref}:{code}"),
        dev_code=code if state.settings.dev_otp else None, expires_at=utcnow() + OTP_TTL,
    ))
    await db.commit()
    return code


async def current(db: AsyncSession, user_id: str, purpose: str, ref: str) -> Otp | None:
    return await db.scalar(
        select(Otp).where(Otp.user_id == user_id, Otp.purpose == purpose, Otp.ref == ref, Otp.consumed.is_(False))
        .order_by(Otp.id.desc()).limit(1)
    )


async def verify(db: AsyncSession, user: User, purpose: str, ref: str, code: str) -> OtpResult:
    otp = await current(db, user.id, purpose, ref)
    if otp is None or otp.expires_at < utcnow():
        return OtpResult.EXPIRED
    if hmac.compare_digest(otp.code_hash, sha256_hex(f"{ref}:{code.strip()}")):
        otp.consumed = True
        await db.commit()
        return OtpResult.OK
    otp.attempts += 1
    if otp.attempts >= MAX_OTP_ATTEMPTS:
        otp.consumed = True
        user.locked_until = utcnow() + LOCKOUT
        await db.commit()
        return OtpResult.LOCKED
    await db.commit()
    return OtpResult.WRONG


async def latest_dev_code(db: AsyncSession) -> dict[str, str | None]:
    otp = await db.scalar(select(Otp).where(Otp.consumed.is_(False)).order_by(Otp.id.desc()).limit(1))
    if otp is None:
        return {"otp": None, "purpose": None, "ref": None}
    return {"otp": otp.dev_code, "purpose": otp.purpose, "ref": otp.ref if otp.purpose == "submit" else None}
