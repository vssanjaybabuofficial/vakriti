"""District officer and platform admin (M12, contract section 5 "Officer" / "Admin").

Scope: a district_officer sees and acts on everything with their district_id; a platform_admin sees everything.
CSC operators and citizens get 403 on every endpoint here. Every write (user created, block, flag resolved, policy
published, rollback) and every full-conversation read (which needs a stated reason, DPDP) is in the audit log."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select

from app.api.cases import case_items
from app.api.common import load_case
from app.assistant.conversations import public_message
from app.auth.deps import require_role
from app.auth.errors import api_error, forbidden, not_found
from app.auth.users import AuthUser
from app.config import get_settings
from app.core import core
from app.policies.service import public_policy
from app.security.masking import mask_payload
from app.store.entities import Client, Conversation, CscCentre, District, Flag, Policy, PortalDraft, UsageCounter, User
from app.store.models import AuditEvent, Case, utcnow

router = APIRouter(tags=["officer"])
admin_router = APIRouter(tags=["admin"])
officer_only = require_role("district_officer")  # platform_admin always passes require_role
admin_only = require_role("platform_admin")

SUBMITTED = {"submitted", "under_review", "query_raised", "approved", "completed", "rejected"}
TERMINAL = {"completed", "rejected", "failed"}
FLAG_STATUSES = {"open", "resolved", "dismissed", "all"}


def district_of(user: AuthUser) -> str | None:
    """None = every district (platform admin, or the prototype's open console)."""
    if user.legacy or user.role == "platform_admin":
        return None
    return user.district_id or "-"  # an officer without a district sees nothing rather than everything


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=utcnow().tzinfo)


def _date(value: str | None, name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError as exc:
        raise api_error(422, "bad_date", f"{name} must be YYYY-MM-DD") from exc


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = "".join(ch for ch in phone if ch.isdigit())
    return f"XXXXXX{digits[-4:]}" if len(digits) >= 4 else "XXXX"


def _actor_id(user: AuthUser) -> str | None:
    return None if user.legacy else user.id


async def _scoped_cases(district: str | None, extra: Any = None) -> list[Case]:
    stmt = select(Case).where(Case.client_id.is_not(None))
    if district is not None:
        stmt = stmt.where(Case.district_id == district)
    if extra is not None:
        stmt = stmt.where(extra)
    async with core.repo.sessions() as s:
        return list((await s.execute(stmt.order_by(Case.created_at.desc()).limit(20000))).scalars())


# ---------------------------------------------------------------- overview / analytics
@router.get("/api/officer/overview")
async def overview(user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    from app.runtime import kill_switch_active

    district = district_of(user)
    cases = await _scoped_cases(district)
    ids = [c.id for c in cases]
    since = utcnow() - timedelta(days=7)
    async with core.repo.sessions() as s:
        drafts = set()
        for i in range(0, len(ids), 500):
            drafts |= {cid for (cid,) in (await s.execute(select(PortalDraft.case_id).where(
                PortalDraft.case_id.in_(ids[i:i + 500])))).all()}
        fq = select(func.count(Flag.id)).where(Flag.status == "open")
        if district is not None:
            fq = fq.where(Flag.district_id == district)
        flags_open = int((await s.execute(fq)).scalar() or 0)
        active = {u for (u,) in (await s.execute(select(User.id).where(User.last_login_at >= since,
                                                                       *_user_scope(district)))).all()}
        active |= {u for (u,) in (await s.execute(select(UsageCounter.user_id).where(
            UsageCounter.day >= since.date(), UsageCounter.user_id.in_(
                select(User.id).where(*_user_scope(district)))))).all()}
    submitted = [c for c in cases if c.submitted_at or c.arn or c.status in SUBMITTED]
    days = [(_aware(c.submitted_at) - _aware(c.created_at)).total_seconds() / 86400
            for c in cases if c.submitted_at and c.created_at]
    return {"cases_total": len(cases), "by_status": dict(Counter(c.status for c in cases)),
            "by_scheme": dict(Counter(c.scheme or "none" for c in cases)),
            "drafts_saved": len(drafts | {c.id for c in cases if c.status == "draft_saved"}),
            "submitted": len(submitted), "completed": sum(1 for c in cases if c.status == "completed"),
            "on_hold": sum(1 for c in cases if c.status == "on_hold_review"),
            "active_users_7d": len(active), "flags_open": flags_open,
            "avg_days_to_submit": round(sum(days) / len(days), 1) if days else None,
            "district_id": district, "live_paused": kill_switch_active()}


def _user_scope(district: str | None) -> list[Any]:
    """WHERE clauses: users in the district, plus citizens whose clients or cases are in it."""
    if district is None:
        return []
    return [or_(User.district_id == district,
                User.id.in_(select(Client.owner_user_id).where(Client.district_id == district,
                                                                Client.owner_user_id.is_not(None))),
                User.id.in_(select(Case.owner_user_id).where(Case.district_id == district,
                                                             Case.owner_user_id.is_not(None))))]


@router.get("/api/officer/analytics")
async def analytics(group_by: str = Query("scheme"), from_: str | None = Query(None, alias="from"),
                    to: str | None = None, user: AuthUser = Depends(officer_only)) -> list[dict[str, Any]]:
    if group_by not in {"scheme", "status", "csc", "week"}:
        raise api_error(422, "bad_group_by", "group_by must be scheme, status, csc or week")
    d_from, d_to = _date(from_, "from"), _date(to, "to")
    counts: Counter[str] = Counter()
    for c in await _scoped_cases(district_of(user)):
        day = _aware(c.created_at).date() if c.created_at else None
        if day is None or (d_from and day < d_from) or (d_to and day > d_to):
            continue
        if group_by == "week":
            y, w, _ = day.isocalendar()
            key = f"{y}-W{w:02d}"
        else:
            key = {"scheme": c.scheme, "status": c.status, "csc": c.csc_id}[group_by] or "none"
        counts[key] += 1
    keys = sorted(counts) if group_by == "week" else sorted(counts, key=lambda k: (-counts[k], k))
    return [{"key": k, "count": counts[k]} for k in keys]


# ---------------------------------------------------------------- users
async def public_users(rows: list[User]) -> list[dict[str, Any]]:
    reasons = await core.users.blocked_reasons([u.id for u in rows if u.status == "blocked"])
    return [{"id": u.id, "role": u.role, "name": u.name, "email": u.email,
             "phone": mask_phone(u.phone) if u.role == "citizen" else u.phone, "csc_id": u.csc_id,
             "district_id": u.district_id, "status": u.status, "blocked_reason": reasons.get(u.id),
             "created_at": _iso(u.created_at), "last_active_at": _iso(u.last_login_at)} for u in rows]


async def _user_in_scope(user_id: str, officer: AuthUser) -> User:
    district = district_of(officer)
    async with core.repo.sessions() as s:
        row = (await s.execute(select(User).where(User.id == user_id, *_user_scope(district)))).scalar()
        exists = row is not None or await s.get(User, user_id) is not None
    if row is None:
        raise forbidden("forbidden", "this user is outside your district") if exists else not_found("user")
    return row


@router.get("/api/officer/users")
async def list_users(role: str | None = None, q: str | None = None, status: str | None = None,
                     limit: int = Query(200, le=1000), user: AuthUser = Depends(officer_only)) -> list[dict[str, Any]]:
    stmt = select(User).where(User.status != "deleted", *_user_scope(district_of(user)))
    if role:
        stmt = stmt.where(User.role == role)
    if status:
        stmt = stmt.where(User.status == status)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.name.ilike(like), User.email.ilike(like), User.phone.ilike(like),
                              User.id == q.strip()))
    async with core.repo.sessions() as s:
        rows = list((await s.execute(stmt.order_by(User.created_at.desc()).limit(limit))).scalars())
    return await public_users(rows)


class StaffIn(BaseModel):
    role: str = "csc_operator"
    email: str
    name: str | None = None
    csc_id: str | None = None
    district_id: str | None = None


async def create_staff(actor: AuthUser, role: str, email: str, name: str | None, district_id: str | None,
                       csc_id: str | None) -> dict[str, Any]:
    from app.auth.firebase import create_staff_user

    email = email.strip().lower()
    if "@" not in email or len(email) > 254:
        raise api_error(422, "bad_email", "a valid email address is required")
    async with core.repo.sessions() as s:
        if (await s.execute(select(User.id).where(User.email == email))).first() is not None:
            raise api_error(409, "user_exists", "an account with this email already exists")
        row = User(role=role, email=email, name=(name or "").strip()[:128] or None, district_id=district_id,
                   csc_id=csc_id, created_by=_actor_id(actor), status="active")
        s.add(row)
        await s.commit()
    if get_settings().auth_mode_resolved() == "firebase":  # dev/none never touch Firebase
        uid = await create_staff_user(email, row.name, {"role": role, "district_id": district_id, "csc_id": csc_id})
        await core.users.update(row.id, firebase_uid=uid)
    await core.repo.append_subject("user", row.id, "staff_created", actor.actor,
                                   {"role": role, "district_id": district_id, "csc_id": csc_id},
                                   actor_user_id=_actor_id(actor))
    return (await public_users([await core.users.row(row.id)]))[0]


@router.post("/api/officer/users")
async def create_operator(body: StaffIn, user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    if body.role != "csc_operator":
        raise api_error(422, "bad_role", "officers create csc_operator accounts (admins create officers)")
    async with core.repo.sessions() as s:
        centre = await s.get(CscCentre, body.csc_id or "")
    if centre is None:
        raise api_error(422, "bad_csc", "unknown csc_id")
    district = district_of(user)
    if district is not None and centre.district_id != district:
        raise forbidden("forbidden", "that CSC centre is outside your district")
    return await create_staff(user, "csc_operator", body.email, body.name, centre.district_id, centre.id)


class ReasonIn(BaseModel):
    reason: str


def _reason(body: ReasonIn) -> str:
    reason = body.reason.strip()
    if len(reason) < 3:
        raise api_error(422, "reason_required", "give a reason (it is recorded in the audit log)")
    return reason[:1000]


def _may_manage(actor: AuthUser, target: User) -> None:
    if not actor.legacy and target.id == actor.id:
        raise api_error(422, "cannot_block_self", "you cannot block or unblock your own account")
    if actor.role == "district_officer" and target.role not in {"citizen", "csc_operator"}:
        raise forbidden("forbidden", "only a platform admin can block officers or admins")


@router.post("/api/officer/users/{user_id}/block")
async def block_user(user_id: str, body: ReasonIn, user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    reason = _reason(body)
    target = await _user_in_scope(user_id, user)
    _may_manage(user, target)
    if target.status == "blocked":
        raise api_error(409, "already_blocked", "this account is already blocked")
    await core.users.block(target.id, reason, _actor_id(user))
    return (await public_users([await core.users.row(target.id)]))[0]


@router.post("/api/officer/users/{user_id}/unblock")
async def unblock_user(user_id: str, body: ReasonIn, user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    reason = _reason(body)
    target = await _user_in_scope(user_id, user)
    _may_manage(user, target)
    if target.status != "blocked":
        raise api_error(409, "not_blocked", "this account is not blocked")
    await core.users.unblock(target.id, reason, _actor_id(user))
    return (await public_users([await core.users.row(target.id)]))[0]


# ---------------------------------------------------------------- flags
async def public_flags(rows: list[Flag]) -> list[dict[str, Any]]:
    uids = {f.user_id for f in rows if f.user_id}
    names: dict[str, str | None] = {}
    if uids:
        async with core.repo.sessions() as s:
            names = dict((await s.execute(select(User.id, User.name).where(User.id.in_(uids)))).all())
    return [{"id": f.id, "user_id": f.user_id, "user_name": names.get(f.user_id or ""), "client_id": f.client_id,
             "case_id": f.case_id, "district_id": f.district_id, "kind": f.kind, "score": f.score,
             "reasons": list(f.reasons or []), "excerpt": f.excerpt or "", "status": f.status,
             "resolution": f.resolution, "created_at": _iso(f.created_at), "resolved_at": _iso(f.resolved_at)}
            for f in rows]


async def _flag(flag_id: str, user: AuthUser) -> Flag:
    async with core.repo.sessions() as s:
        flag = await s.get(Flag, flag_id)
    if flag is None:
        raise not_found("flag")
    district = district_of(user)
    if district is not None and flag.district_id != district:
        raise forbidden("forbidden", "this flag is outside your district")
    return flag


@router.get("/api/officer/flags")
async def list_flags(status: str = "open", kind: str | None = None, limit: int = Query(200, le=1000),
                     user: AuthUser = Depends(officer_only)) -> list[dict[str, Any]]:
    if status not in FLAG_STATUSES:
        raise api_error(422, "bad_status", "status must be open, resolved, dismissed or all")
    stmt = select(Flag)
    if status != "all":
        stmt = stmt.where(Flag.status == status)
    if kind:
        stmt = stmt.where(Flag.kind == kind)
    district = district_of(user)
    if district is not None:
        stmt = stmt.where(Flag.district_id == district)
    async with core.repo.sessions() as s:
        rows = list((await s.execute(stmt.order_by(Flag.score.desc(), Flag.created_at.desc()).limit(limit)))
                    .scalars())
    return await public_flags(rows)


class ResolveIn(BaseModel):
    action: str
    note: str = ""


async def hold_case(case: Case, user: AuthUser, note: str, flag_id: str | None) -> bool:
    """Officer hold: the case waits in on_hold_review until a CSC operator or officer clears it (audited)."""
    if case.status in TERMINAL or case.status == "on_hold_review":
        return False
    state = dict(case.risk_state or {})
    state["officer_hold"] = {"by": user.id, "note": note, "flag": flag_id, "at": utcnow().isoformat()}
    state["cleared_kinds"] = [k for k in state.get("cleared_kinds") or [] if k != "officer_hold"]
    reasons = [r for r in case.risk_reasons or [] if not (isinstance(r, dict) and r.get("kind") == "officer_hold")]
    reasons.append({"kind": "officer_hold", "text": note, "score": 0})
    await core.repo.update_case(case.id, status="on_hold_review", hold_prev_status=case.status, risk_state=state,
                                risk_reasons=reasons)
    await core.repo.append(case.id, "case_held", user.actor, {"reason": "officer_hold", "note": note,
                                                              "flag": flag_id}, actor_user_id=_actor_id(user))
    from app.events import bus

    bus.publish(case.id, "case_card", {"id": case.id, "status": "on_hold_review"})
    return True


@router.post("/api/officer/flags/{flag_id}/resolve")
async def resolve_flag(flag_id: str, body: ResolveIn, user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    flag = await _flag(flag_id, user)
    if body.action not in {"dismiss", "block", "hold_cases"}:
        raise api_error(422, "bad_action", "action must be dismiss, block or hold_cases")
    if flag.status != "open":
        raise api_error(409, "flag_not_open", f"this flag is already {flag.status}")
    note = body.note.strip()[:1000]
    if body.action != "dismiss" and len(note) < 3:
        raise api_error(422, "note_required", "say why (it is recorded in the audit log)")
    detail: dict[str, Any] = {"action": body.action, "note": note}
    if body.action == "block":
        if not flag.user_id:
            raise api_error(422, "no_user", "this flag is not about an account (resolve it with hold_cases)")
        target = await _user_in_scope(flag.user_id, user)
        _may_manage(user, target)
        if target.status != "blocked":
            await core.users.block(target.id, note, _actor_id(user))
        detail["blocked_user"] = target.id
    elif body.action == "hold_cases":
        district = district_of(user)
        cond = [Case.id == flag.case_id] if flag.case_id else []
        if flag.user_id:
            cond.append(Case.owner_user_id == flag.user_id)
        held: list[str] = []
        if cond:
            for case in await _scoped_cases(district, or_(*cond)):
                if await hold_case(case, user, note, flag.id):
                    held.append(case.id)
        detail["held_cases"] = held
    async with core.repo.sessions() as s:
        row = await s.get(Flag, flag.id)
        row.status = "dismissed" if body.action == "dismiss" else "resolved"
        row.resolution, row.resolved_by, row.resolved_at = detail, _actor_id(user), utcnow()
        await s.commit()
        flag = row
    await core.repo.append_subject("flag", flag.id, "flag_resolved", user.actor, detail, actor_user_id=_actor_id(user))
    if flag.case_id:
        await core.repo.append(flag.case_id, "flag_resolved", user.actor, {"flag": flag.id, "action": body.action},
                               actor_user_id=_actor_id(user))
    return (await public_flags([flag]))[0]


@router.get("/api/officer/flags/{flag_id}/conversation")
async def flag_conversation(flag_id: str, reason: str = Query(""), limit: int = Query(500, le=1000),
                            user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    """Full chat access (DPDP): only with a stated reason, and every access is in the audit log."""
    reason = reason.strip()
    if len(reason) < 5:
        raise api_error(422, "reason_required", "state why you need to read this conversation (min 5 characters)")
    flag = await _flag(flag_id, user)
    stmt = select(Conversation)
    if flag.case_id:
        stmt = stmt.where(Conversation.case_id == flag.case_id)
    elif flag.client_id:
        stmt = stmt.where(Conversation.client_id == flag.client_id)
    elif flag.user_id:
        stmt = stmt.where(Conversation.user_id == flag.user_id)
    else:
        stmt = None
    convs: list[Conversation] = []
    if stmt is not None:
        async with core.repo.sessions() as s:
            convs = list((await s.execute(stmt.order_by(Conversation.updated_at.desc()))).scalars())
    conv = convs[0] if convs else None
    messages = await core.conversations.messages(conv.id, 0, limit) if conv else []
    payload = {"reason": reason, "conversation": conv.id if conv else None, "messages": len(messages)}
    await core.repo.append_subject("flag", flag.id, "conversation_accessed", user.actor, payload,
                                   actor_user_id=_actor_id(user))
    if flag.user_id:
        await core.repo.append_subject("user", flag.user_id, "conversation_accessed", user.actor,
                                       {**payload, "flag": flag.id}, actor_user_id=_actor_id(user))
    return {"flag_id": flag.id, "conversation_id": conv.id if conv else None,
            "conversations": [c.id for c in convs], "messages": [public_message(m) for m in messages]}


# ---------------------------------------------------------------- cases
@router.get("/api/officer/cases")
async def officer_cases(status: str | None = None, scheme: str | None = None, limit: int = Query(200, le=1000),
                        user: AuthUser = Depends(officer_only)) -> list[dict[str, Any]]:
    extra = []
    if status:
        extra.append(Case.status == status)
    if scheme:
        extra.append(Case.scheme == scheme.upper())
    rows = await _scoped_cases(district_of(user), and_(*extra) if extra else None)
    return await case_items(rows[:limit])


# ---------------------------------------------------------------- policies
def _policy_visible(p: Policy, user: AuthUser) -> bool:
    district = district_of(user)
    return district is None or p.district_id in (None, district)


async def _policy(pid: str, user: AuthUser, write: bool = False) -> Policy:
    p = await core.policies.get(pid)
    if p is None:
        raise not_found("policy")
    district = district_of(user)
    if not _policy_visible(p, user) or (write and district is not None and p.district_id != district):
        raise forbidden("forbidden", "this policy belongs to another district")
    return p


@router.get("/api/officer/policies")
async def list_policies(user: AuthUser = Depends(officer_only)) -> list[dict[str, Any]]:
    async with core.repo.sessions() as s:
        rows = list((await s.execute(select(Policy).order_by(Policy.created_at.desc()).limit(500))).scalars())
    return [public_policy(p) for p in rows if _policy_visible(p, user)]


@router.post("/api/officer/policies")
async def upload_policy(file: UploadFile = File(...), title: str = Form(...), scheme_code: str | None = Form(None),
                        user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    s = get_settings()
    data = await file.read()
    if not data:
        raise api_error(422, "empty_file", "the file is empty")
    if len(data) > s.policy_max_mb * 1024 * 1024:
        raise api_error(422, "file_too_large", f"policy PDFs up to {s.policy_max_mb} MB")
    if not data.lstrip()[:5].startswith(b"%PDF"):
        raise api_error(422, "not_a_pdf", "upload the policy as a PDF")
    if not title.strip():
        raise api_error(422, "title_required", "give the policy a title")
    code = (scheme_code or "").strip().upper() or None
    if code and not core.registry.is_public(code):
        raise api_error(422, "unknown_scheme", f"scheme_code must be one of {', '.join(core.registry.public_codes)}")
    row = await core.policies.create(user, title, code, data)
    await core.worker.enqueue("policy_extract", {"policy_id": row.id}, dedupe_key=f"policy:{row.id}")
    return {"id": row.id, "status": row.status}


@router.get("/api/officer/policies/{pid}")
async def get_policy(pid: str, user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    return public_policy(await _policy(pid, user))


@router.post("/api/officer/policies/{pid}/publish")
async def publish_policy(pid: str, user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    p = await _policy(pid, user, write=True)
    return public_policy(await core.policies.publish(p, user))


# ---------------------------------------------------------------- schemes and audit
async def scheme_versions() -> list[dict[str, Any]]:
    out = []
    for code in core.registry.public_codes:
        try:
            active = core.registry.active(code).version
        except KeyError:
            continue
        out.append({"code": code, "active_version": active, "versions": await core.registry.versions(code)})
    return out


@router.get("/api/officer/schemes")
async def list_scheme_versions(user: AuthUser = Depends(officer_only)) -> list[dict[str, Any]]:
    return await scheme_versions()


def _event(e: AuditEvent) -> dict[str, Any]:
    return {"seq": e.seq, "ts": _iso(e.ts), "kind": e.kind, "action": e.kind, "actor": e.actor,
            "case_id": e.case_id, "subject_type": e.subject_type, "subject_id": e.subject_id,
            "actor_user_id": e.actor_user_id, "payload": mask_payload(dict(e.payload or {})), "hash": e.hash}


@router.get("/api/officer/audit")
async def audit(case_id: str | None = None, limit: int = Query(200, le=1000),
                user: AuthUser = Depends(officer_only)) -> dict[str, Any]:
    """One case: its full chain. Without case_id: the most recent events in scope (district cases, and the
    flags/users/policies of the district), each chain they belong to re-verified."""
    if case_id:
        await load_case(case_id, user)
        events = await core.repo.events(case_id)
        return {"chain_valid": await core.repo.verify_chain(case_id), "events": [_event(e) for e in events]}
    district = district_of(user)
    stmt = select(AuditEvent)
    if district is not None:
        flag_ids = select(Flag.id).where(Flag.district_id == district)
        user_ids = select(User.id).where(*_user_scope(district))
        policy_ids = select(Policy.id).where(Policy.district_id == district)
        client_ids = select(Client.id).where(Client.district_id == district)
        stmt = stmt.where(or_(AuditEvent.case_id.in_(select(Case.id).where(Case.district_id == district)),
                              (AuditEvent.subject_type == "flag") & AuditEvent.subject_id.in_(flag_ids),
                              (AuditEvent.subject_type == "user") & AuditEvent.subject_id.in_(user_ids),
                              (AuditEvent.subject_type == "policy") & AuditEvent.subject_id.in_(policy_ids),
                              (AuditEvent.subject_type == "client") & AuditEvent.subject_id.in_(client_ids)))
    async with core.repo.sessions() as s:
        rows = list((await s.execute(stmt.order_by(AuditEvent.seq.desc()).limit(limit))).scalars())
    valid = True
    for key in dict.fromkeys((e.case_id, e.subject_type, e.subject_id) for e in rows):
        cid, stype, sid = key
        ok = await core.repo.verify_chain(cid) if cid else await core.repo.verify_subject_chain(stype, sid)
        valid = valid and ok
    return {"chain_valid": valid, "events": [_event(e) for e in rows]}


# ---------------------------------------------------------------- platform admin
class OfficerIn(BaseModel):
    email: str
    name: str | None = None
    district_id: str


@admin_router.post("/api/admin/officers")
async def create_officer(body: OfficerIn, user: AuthUser = Depends(admin_only)) -> dict[str, Any]:
    async with core.repo.sessions() as s:
        if await s.get(District, body.district_id) is None:
            raise api_error(422, "bad_district", "unknown district_id")
    return await create_staff(user, "district_officer", body.email, body.name, body.district_id, None)


class RollbackIn(BaseModel):
    version: str


@admin_router.post("/api/admin/schemes/{code}/rollback")
async def rollback_scheme(code: str, body: RollbackIn, user: AuthUser = Depends(admin_only)) -> dict[str, Any]:
    code = code.upper()
    if not core.registry.is_public(code):
        raise not_found("scheme")
    before = core.registry.active(code).version
    try:
        await core.registry.activate(code, body.version, actor_user_id=_actor_id(user))
    except KeyError as exc:
        raise api_error(404, "not_found", f"{code} has no version {body.version}") from exc
    await core.repo.append_subject("scheme", code, "scheme_rolled_back", user.actor,
                                   {"from": before, "to": body.version}, actor_user_id=_actor_id(user))
    return next(v for v in await scheme_versions() if v["code"] == code)


class KillSwitchIn(BaseModel):
    on: bool
    reason: str = ""


@admin_router.get("/api/admin/kill-switch")
async def get_kill_switch(user: AuthUser = Depends(admin_only)) -> dict[str, Any]:
    from app.runtime import state

    return state.public()


@admin_router.post("/api/admin/kill-switch")
async def set_kill_switch(body: KillSwitchIn, user: AuthUser = Depends(admin_only)) -> dict[str, Any]:
    """Turn the runtime kill switch on or off in this process (VAKRITI_KILL_SWITCH=true still wins)."""
    from app.runtime import state

    state.set_kill_switch(body.on, body.reason.strip()[:300] or ("admin" if body.on else None))
    await core.repo.append_subject("security", "kill-switch", "kill_switch_on" if body.on else "kill_switch_off",
                                   user.actor, {"reason": body.reason[:300]}, actor_user_id=_actor_id(user))
    return state.public()

