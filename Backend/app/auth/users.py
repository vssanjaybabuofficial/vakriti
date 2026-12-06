"""Users: dev login, Firebase first-login linking, the per-request user cache and blocking."""
from __future__ import annotations

import logging
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select

from app.auth.errors import api_error, forbidden
from app.store.entities import AccountBlock, Client, CscCentre, District, User
from app.store.models import utcnow

log = logging.getLogger(__name__)
ROLES = ("citizen", "csc_operator", "district_officer", "platform_admin")
STAFF_ROLES = ("csc_operator", "district_officer", "platform_admin")
LANGS = ("en", "ta", "hi")
_PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")


@dataclass
class AuthUser:
    id: str
    role: str
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    language: str = "en"
    district_id: str | None = None
    csc_id: str | None = None
    status: str = "active"
    self_client_id: str | None = None
    step_up_until: datetime | None = None
    firebase_uid: str | None = None
    legacy: bool = False  # VAKRITI_AUTH_MODE=none: the prototype's open API

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF_ROLES

    def stepped_up(self, now: datetime | None = None) -> bool:
        if self.legacy:
            return True
        until = self.step_up_until
        if until is None:
            return False
        if until.tzinfo is None:
            until = until.replace(tzinfo=utcnow().tzinfo)
        return until > (now or utcnow())

    def public(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items()
                if k in {"id", "role", "name", "phone", "email", "language", "district_id", "csc_id", "status",
                         "self_client_id"}}

    @property
    def actor(self) -> str:
        """Audit actor label (role, never the name)."""
        return {"citizen": "citizen", "csc_operator": "operator", "district_officer": "officer",
                "platform_admin": "admin"}.get(self.role, self.role)


LEGACY_USER = AuthUser(id="legacy", role="platform_admin", name="Prototype console", legacy=True)


def to_auth_user(u: User) -> AuthUser:
    return AuthUser(id=u.id, role=u.role, name=u.name, phone=u.phone, email=u.email, language=u.language or "en",
                    district_id=u.district_id, csc_id=u.csc_id, status=u.status, self_client_id=u.self_client_id,
                    step_up_until=u.step_up_until, firebase_uid=u.firebase_uid)


class UserService:
    def __init__(self, repo: Any, cache_seconds: float = 60.0) -> None:
        self.repo = repo
        self.cache_seconds = cache_seconds
        self._cache: dict[str, tuple[float, AuthUser]] = {}

    # ------------------------------------------------------------------ cache
    async def get(self, user_id: str, fresh: bool = False) -> AuthUser | None:
        hit = self._cache.get(user_id)
        if hit and not fresh and hit[0] > time.monotonic():
            return hit[1]
        async with self.repo.sessions() as s:
            row = await s.get(User, user_id)
        if row is None:
            self._cache.pop(user_id, None)
            return None
        user = to_auth_user(row)
        self._cache[user_id] = (time.monotonic() + self.cache_seconds, user)
        return user

    def invalidate(self, user_id: str) -> None:
        self._cache.pop(user_id, None)

    async def row(self, user_id: str) -> User | None:
        async with self.repo.sessions() as s:
            return await s.get(User, user_id)

    async def update(self, user_id: str, **fields: Any) -> AuthUser:
        async with self.repo.sessions() as s:
            row = await s.get(User, user_id)
            if row is None:
                raise KeyError(user_id)
            for k, v in fields.items():
                setattr(row, k, v)
            await s.commit()
        self.invalidate(user_id)
        user = await self.get(user_id)
        assert user is not None
        return user

    # ------------------------------------------------------------------ login
    async def dev_login(self, body: dict[str, Any]) -> AuthUser:
        role = body.get("role")
        if role not in ROLES:
            raise api_error(422, "bad_role", f"role must be one of {', '.join(ROLES)}")
        lang = body.get("language") if body.get("language") in LANGS else "en"
        async with self.repo.sessions() as s:
            district_id, csc_id = body.get("district_id"), body.get("csc_id")
            if role == "citizen":
                phone = str(body.get("phone") or "").replace(" ", "")
                if not _PHONE_RE.match(phone):
                    raise api_error(422, "bad_phone", "a mobile number is required, e.g. +919000000001")
                row = (await s.execute(select(User).where(User.phone == phone, User.role == "citizen"))).scalar()
                ident = {"phone": phone}
                district_id = district_id if district_id and await s.get(District, district_id) else None
                csc_id = None
            else:
                email = str(body.get("email") or "").strip().lower()
                if "@" not in email:
                    raise api_error(422, "bad_email", "staff sign in with an email address")
                row = (await s.execute(select(User).where(User.email == email))).scalar()
                ident = {"email": email}
                if role == "csc_operator":
                    centre = await s.get(CscCentre, csc_id or "")
                    if centre is None:
                        raise api_error(422, "bad_csc", "unknown csc_id (try CSC-N-001)")
                    district_id = centre.district_id
                elif role == "district_officer":
                    if not district_id or await s.get(District, district_id) is None:
                        raise api_error(422, "bad_district", "unknown district_id (try D-NORTH)")
                    csc_id = None
                else:
                    district_id = csc_id = None
            if row is not None and row.role != role:
                raise api_error(409, "role_mismatch", f"this account is a {row.role}")
            if row is None:
                row = User(role=role, name=body.get("name"), language=lang, district_id=district_id, csc_id=csc_id,
                           **ident)
                s.add(row)
            elif row.status == "blocked":
                raise forbidden("account_blocked", "this account is blocked; contact your district office")
            row.last_login_at = utcnow()
            if body.get("name") and not row.name:
                row.name = body["name"]
            await s.commit()
            user_id = row.id
        if role == "citizen":
            await self.ensure_self_client(user_id)
        self.invalidate(user_id)
        user = await self.get(user_id)
        assert user is not None
        return user

    async def from_firebase(self, claims: dict[str, Any]) -> AuthUser:
        """Map a verified Firebase token to a user row. Citizens self-sign-up (phone OTP); staff accounts must
        already exist (created by a higher role) and are linked on first sign-in by email."""
        uid = claims["uid"] if "uid" in claims else claims["sub"]
        async with self.repo.sessions() as s:
            row = (await s.execute(select(User).where(User.firebase_uid == uid))).scalar()
            if row is None:
                phone, email = claims.get("phone_number"), (claims.get("email") or "").lower() or None
                conds = [c for c in (User.phone == phone if phone else None, User.email == email if email else None)
                         if c is not None]
                row = (await s.execute(select(User).where(or_(*conds), User.firebase_uid.is_(None)))).scalar() \
                    if conds else None
                if row is None:
                    claimed = claims.get("role", "citizen")
                    if claimed != "citizen" or not phone:
                        raise forbidden("no_account", "staff accounts are created by a district officer")
                    row = User(role="citizen", phone=phone, name=claims.get("name"), firebase_uid=uid)
                    s.add(row)
                else:
                    row.firebase_uid = uid
            row.last_login_at = utcnow()
            await s.commit()
            user_id, role = row.id, row.role
        if role == "citizen":
            await self.ensure_self_client(user_id)
        user = await self.get(user_id, fresh=True)
        assert user is not None
        return user

    async def ensure_self_client(self, user_id: str) -> str:
        async with self.repo.sessions() as s:
            row = await s.get(User, user_id)
            assert row is not None
            if row.self_client_id:
                return row.self_client_id
            client = Client(name=row.name, phone=row.phone, language=row.language, district_id=row.district_id,
                            owner_user_id=row.id, created_by=row.id, profile={"self": True})
            s.add(client)
            await s.flush()
            row.self_client_id = client.id
            await s.commit()
            return client.id

    # ------------------------------------------------------------------ step-up and blocks
    async def grant_step_up(self, user_id: str, minutes: int) -> datetime:
        until = utcnow() + timedelta(minutes=minutes)
        await self.update(user_id, step_up_until=until)
        return until

    async def block(self, user_id: str, reason: str, by: str | None) -> None:
        async with self.repo.sessions() as s:
            row = await s.get(User, user_id)
            if row is None:
                raise KeyError(user_id)
            row.status = "blocked"
            s.add(AccountBlock(user_id=user_id, reason=reason, blocked_by=by))
            await s.commit()
            uid = row.firebase_uid
        self.invalidate(user_id)
        await self.repo.append_subject("user", user_id, "account_blocked", "officer", {"reason": reason},
                                       actor_user_id=by)
        await self._firebase_disable(uid, True, user_id)

    @staticmethod
    async def _firebase_disable(uid: str | None, disabled: bool, user_id: str) -> None:
        """Firebase is only touched when it is the configured auth mode (dev/none never call Google)."""
        from app.config import get_settings

        if not uid or get_settings().auth_mode_resolved() != "firebase":
            return
        from app.auth.firebase import revoke_and_disable

        try:
            if disabled:
                await revoke_and_disable(uid, True)
            else:
                from app.auth.firebase import enable_user

                await enable_user(uid)
        except Exception:  # noqa: BLE001 - the local block already applies on every request
            log.warning("could not update Firebase for user %s (disabled=%s)", user_id, disabled)

    async def blocked_reasons(self, user_ids: list[str]) -> dict[str, str]:
        """The reason of each user's current (not lifted) block."""
        if not user_ids:
            return {}
        async with self.repo.sessions() as s:
            rows = (await s.execute(select(AccountBlock).where(AccountBlock.user_id.in_(user_ids),
                                                               AccountBlock.lifted_at.is_(None))
                                    .order_by(AccountBlock.created_at))).scalars().all()
        return {b.user_id: b.reason for b in rows}

    async def unblock(self, user_id: str, reason: str, by: str | None) -> None:
        async with self.repo.sessions() as s:
            row = await s.get(User, user_id)
            if row is None:
                raise KeyError(user_id)
            row.status = "active"
            blocks = (await s.execute(select(AccountBlock).where(AccountBlock.user_id == user_id,
                                                                 AccountBlock.lifted_at.is_(None)))).scalars()
            for b in blocks:
                b.lifted_at, b.lifted_by, b.lift_reason = utcnow(), by, reason
            await s.commit()
            uid = row.firebase_uid
        self.invalidate(user_id)
        await self._firebase_disable(uid, False, user_id)
        await self.repo.append_subject("user", user_id, "account_unblocked", "officer", {"reason": reason},
                                       actor_user_id=by)
