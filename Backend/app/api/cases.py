"""Cases, documents, draft proposals and holds.

The prototype endpoints at these paths are kept (same paths, superset responses): a case with a `client_id` is a
2.0 case and goes through the new services; a prototype case (no client) still goes through the Supervisor."""
from __future__ import annotations

from datetime import UTC, timedelta
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.common import load_case, load_client, load_document
from app.assistant.drafts import ACTION as DRAFT_ACTION
from app.auth.deps import current_user, require_step_up
from app.auth.errors import api_error, not_found
from app.auth.policy import authorize
from app.auth.users import AuthUser
from app.config import get_settings
from app.core import core
from app.guardian.guardian import PolicyViolation
from app.security.masking import mask_payload
from app.store.entities import Client
from app.store.models import Case, utcnow

router = APIRouter(tags=["cases"])


# Internal Guardian codes -> the standard API error codes (contract section 7)
CODE_MAP = {"no_consent": "consent_required"}


def _conflict(pv: PolicyViolation) -> Exception:
    return api_error(409, CODE_MAP.get(pv.code, pv.code), str(pv))


def hold_reason(case: Case) -> str | None:
    """A one-line reason for a held case (staff views); citizens only ever see 'needs a manual check'."""
    if case.status != "on_hold_review":
        return None
    officer_hold = (case.risk_state or {}).get("officer_hold")
    if isinstance(officer_hold, dict) and officer_hold.get("note"):
        return str(officer_hold["note"])
    cleared = set((case.risk_state or {}).get("cleared_kinds") or [])
    reasons = [r for r in case.risk_reasons or [] if isinstance(r, dict)]
    open_reasons = [r for r in reasons if r.get("kind") not in cleared] or reasons
    if open_reasons:
        return str(open_reasons[-1].get("text") if open_reasons[-1].get("kind") == "officer_hold"
                   else open_reasons[0].get("text") or open_reasons[0].get("kind"))
    return "needs a manual check"


CITIZEN_HOLD_TEXT = "needs a manual check"
# Audit events that carry risk evidence or staff notes: citizens see that they happened, not why.
STAFF_DETAIL_EVENTS = frozenset({"risk_checked", "case_held", "hold_cleared", "flag_resolved", "fraud_intent_flagged",
                                 "conversation_accessed"})
CITIZEN_SAFE_KEYS = frozenset({"restored_status", "trigger"})


def _citizen(user: AuthUser | None) -> bool:
    return user is not None and not user.legacy and user.role == "citizen"


def citizen_safe(view: dict[str, Any], status: str | None) -> dict[str, Any]:
    """Citizens never see the fraud-check evidence or an officer's note (SECURITY.md: 'needs a manual check')."""
    return {**view, "hold_reason": CITIZEN_HOLD_TEXT if status == "on_hold_review" else None, "risk_score": 0,
            "risk": {"score": 0, "reasons": []}}


async def client_names(client_ids: set[str]) -> dict[str, str | None]:
    ids = {c for c in client_ids if c}
    if not ids:
        return {}
    async with core.repo.sessions() as s:
        rows = (await s.execute(select(Client.id, Client.name).where(Client.id.in_(ids)))).all()
    return dict(rows)


def case_item(c: Case, names: dict[str, str | None], user: AuthUser | None = None) -> dict[str, Any]:
    """GET /api/cases (and officer lists) item."""
    item = {"id": c.id, "client_id": c.client_id, "client_name": names.get(c.client_id or ""),
            "status": c.status, "scheme": c.scheme, "scheme_version": c.scheme_version, "arn": c.arn,
            "beneficiary": (c.facts or {}).get("beneficiary_name") or (c.facts or {}).get("applicant_name"),
            "risk_score": c.risk_score or 0, "risk": {"score": c.risk_score or 0, "reasons": c.risk_reasons or []},
            "hold_reason": hold_reason(c), "channel": c.channel, "csc_id": c.csc_id, "district_id": c.district_id,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None}
    return citizen_safe(item, c.status) if _citizen(user) else item


async def case_items(rows: list[Case], user: AuthUser | None = None) -> list[dict[str, Any]]:
    names = await client_names({c.client_id for c in rows if c.client_id})
    return [case_item(c, names, user) for c in rows]


async def case_view(case: Case, user: AuthUser | None = None) -> dict[str, Any]:
    if case.client_id:
        card = await core.cases.card(case)
        names = await client_names({case.client_id})
        view = {**card, "client_name": names.get(case.client_id), "hold_reason": hold_reason(case),
                "updated_at": case.updated_at.isoformat() if case.updated_at else None}
        if _citizen(user):
            view = citizen_safe(view, case.status)
            view.pop("risk_score")  # the card has no risk_score key; keep its shape
        return view
    return await core.supervisor.get_case_status(case.id)  # prototype console card


# ---------------------------------------------------------------- list / create / read
@router.get("/api/cases")
async def list_cases(client_id: str | None = None, status: str | None = None, limit: int = Query(200, le=1000),
                     user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    stmt = select(Case)
    if client_id:
        await load_client(client_id, user)
        stmt = stmt.where(Case.client_id == client_id)
    if not user.legacy:
        if user.role == "citizen":
            stmt = stmt.where(Case.owner_user_id == user.id)
        elif user.role == "csc_operator":
            stmt = stmt.where(Case.csc_id == user.csc_id)
        elif user.role == "district_officer":
            stmt = stmt.where(Case.district_id == user.district_id)
    if status:
        stmt = stmt.where(Case.status == status)
    async with core.repo.sessions() as s:
        rows = (await s.execute(stmt.order_by(Case.created_at.desc()).limit(limit))).scalars().all()
    return await case_items(list(rows), user)


class CaseIn(BaseModel):
    client_id: str | None = None
    scheme: str | None = None


@router.post("/api/cases")
async def create_case(body: CaseIn | None = None, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """With `client_id`: a 2.0 case for that client. Without: the prototype's open counter case (staff only)."""
    body = body or CaseIn()
    client_id = body.client_id or (user.self_client_id if user.role == "citizen" else None)
    if client_id:
        client = await load_client(client_id, user, "update")
        if body.scheme and not core.registry.is_public(body.scheme.upper()):
            raise api_error(422, "unknown_scheme", f"choose one of {', '.join(core.registry.public_codes)}")
        if not (user.legacy or user.role in {"citizen", "csc_operator", "platform_admin"}):
            raise api_error(403, "forbidden", "officers review cases; citizens and CSC operators open them")
        case = await core.cases.create(user, client, body.scheme.upper() if body.scheme else None,
                                       "app" if user.role == "citizen" else "csc")
        await core.repo.append(case.id, "case_created", user.actor, {"client_id": client_id},
                               actor_user_id=None if user.legacy else user.id)
        if core.abuse is not None:
            await core.abuse.on_case_created(user)
        return await case_view(await core.repo.get_case(case.id), user)
    if not (user.legacy or user.is_staff):
        raise api_error(422, "client_required", "client_id is required")
    case = await core.repo.create_case(**({"csc_id": user.csc_id} if user.csc_id else {}),
                                       **({"district_id": user.district_id} if user.district_id else {}))
    return await core.supervisor.get_case_status(case.id)


@router.get("/api/cases/{case_id}")
async def get_case(case_id: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    return await case_view(await load_case(case_id, user), user)


@router.get("/api/cases/{case_id}/timeline")
async def case_timeline(case_id: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    await load_case(case_id, user)
    events = await core.repo.events(case_id)
    citizen = _citizen(user)

    def payload(e: Any) -> dict[str, Any]:
        p = mask_payload(dict(e.payload or {}))
        if citizen and (e.kind in STAFF_DETAIL_EVENTS or e.kind.startswith("flag_")):
            p = {k: v for k, v in p.items() if k in CITIZEN_SAFE_KEYS}
        return p

    return {"chain_valid": await core.repo.verify_chain(case_id),
            "events": [{"seq": e.seq, "ts": e.ts.isoformat(), "kind": e.kind, "action": e.kind, "actor": e.actor,
                        "case_id": e.case_id, "payload": payload(e)} for e in events]}


@router.get("/api/cases/{case_id}/events")
async def case_events(case_id: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """Prototype console: the raw hash-chained audit log (staff); citizens get the masked timeline."""
    if user.role == "citizen":
        return await case_timeline(case_id, user)
    await load_case(case_id, user)
    events = await core.repo.events(case_id)
    return {"chain_valid": await core.repo.verify_chain(case_id),
            "events": [{"seq": e.seq, "ts": e.ts.isoformat(), "kind": e.kind, "actor": e.actor, "payload": e.payload}
                       for e in events]}


# ---------------------------------------------------------------- documents
@router.post("/api/cases/{case_id}/documents")
async def upload_document(case_id: str, file: UploadFile = File(...), doc_type: str | None = Form(None),
                          user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    case = await load_case(case_id, user, "update")
    data = await file.read()
    if not data:
        raise api_error(422, "empty_file", "the file is empty")
    if len(data) > 20 * 1024 * 1024:
        raise api_error(422, "file_too_large", "upload files up to 20 MB (they are compressed to 200 KB)")
    if not case.client_id:  # prototype case
        return await core.supervisor.add_document(case_id, data, file.content_type or "image/jpeg", doc_type,
                                                  "counter")
    scheme = core.cases.scheme_of(case)
    max_kb = None
    if scheme is not None and doc_type:
        spec = next((d for d in scheme.documents if d.get("type") == doc_type), None)
        max_kb = (spec or {}).get("max_kb")
    try:
        return await core.documents.add(case, data, file.content_type, doc_type,
                                        "app" if user.role == "citizen" else "counter",
                                        None if user.legacy else user.id, max_kb=max_kb)
    except ValueError as exc:
        raise api_error(422, "bad_document", str(exc)) from exc


@router.get("/api/documents/{doc_id}/download")
async def download_document(doc_id: str, user: AuthUser = Depends(current_user)) -> Response:
    doc = await load_document(doc_id, user)
    require_step_up(user)
    try:
        data = core.documents.read(doc)
    except FileNotFoundError as exc:
        raise not_found("document file") from exc
    await core.repo.append(doc.case_id, "document_downloaded", user.actor, {"document": doc.id},
                           subject_type="client", subject_id=doc.client_id,
                           actor_user_id=None if user.legacy else user.id)
    return Response(data, media_type=doc.mime or "application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{doc.doc_type}-{doc.id}.pdf"',
                             "Cache-Control": "no-store"})


# ---------------------------------------------------------------- draft proposals (Guardian)
class ProposeIn(BaseModel):
    language: str | None = None


@router.post("/api/cases/{case_id}/draft/propose")
async def propose_draft(case_id: str, body: ProposeIn | None = None,
                        user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    case = await load_case(case_id, user, "update")
    lang = (body.language if body else None) or case.language or user.language
    try:
        return await core.drafts.propose(case_id, user, lang)
    except PolicyViolation as pv:
        raise _conflict(pv) from pv


class ConfirmIn(BaseModel):
    confirmed: bool = True
    corrections: dict[str, Any] | None = None
    language: str | None = None


def _citizen_must_act(prop: Any, user: AuthUser) -> None:
    if prop.audience == "citizen" and user.role != "citizen" and not user.legacy:
        raise api_error(403, "citizen_must_confirm", "the citizen confirms this in their app")


async def _proposal(pid: str, user: AuthUser) -> Any:
    try:
        prop = await core.guardian.fetch(pid)
    except KeyError as exc:
        raise not_found("proposal") from exc
    await load_case(prop.case_id, user, "update")
    return prop


@router.post("/api/proposals/{pid}/confirm")
async def confirm_proposal(pid: str, body: ConfirmIn, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    prop = await _proposal(pid, user)
    if prop.action != DRAFT_ACTION:  # prototype read-back -> submit flow
        try:
            return await core.supervisor.confirm_read_back(prop.case_id, pid, body.confirmed, body.corrections)
        except PolicyViolation as pv:
            raise _conflict(pv) from pv
    _citizen_must_act(prop, user)
    if prop.state.value != "awaiting_confirmation":  # checked before any correction touches the facts
        raise api_error(409, "bad_state", f"proposal {pid} is {prop.state.value}, expected awaiting_confirmation")
    case = await core.repo.get_case(prop.case_id)
    corrections = body.corrections
    if corrections:
        scheme = core.cases.scheme_of(case)
        from app.assistant.cases import normalize

        clean: dict[str, Any] = {}
        for k, v in corrections.items():
            value, err = normalize(scheme, k, v) if scheme is not None else (v, None)
            if err:
                raise api_error(422, "bad_correction", err)
            clean[k] = value
        await core.cases.set_facts(case.id, clean, "correction", None if user.legacy else user.id)
        await core.cases.check_eligibility(case.id)  # the rules decide again on the corrected facts
        corrections = clean
    try:
        res = await core.guardian.confirm(pid, body.confirmed, corrections, language=body.language or case.language,
                                          actor=user.actor)
    except PolicyViolation as pv:
        raise _conflict(pv) from pv
    if res.state.value == "rejected":
        await core.cases.set_status(prop.case_id, "documents")
    elif res.state.value == "awaiting_confirmation":  # corrected: a new card to confirm
        await core.cases.set_status(prop.case_id, "readback")
    undo_seconds = core.guardian.undo_seconds_for(res.action)
    due = res.due_at or (utcnow() + timedelta(seconds=undo_seconds))
    if due.tzinfo is None:
        due = due.replace(tzinfo=UTC)
    return {**res.public(), "undo_seconds": undo_seconds,
            "undo_until": due.isoformat() if res.state.value == "undo_window" else None}


@router.post("/api/proposals/{pid}/undo")
async def undo(pid: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    prop = await _proposal(pid, user)
    _citizen_must_act(prop, user)
    try:
        res = await core.guardian.undo(pid, actor=user.actor)
    except PolicyViolation as pv:
        raise _conflict(pv) from pv
    if prop.action == DRAFT_ACTION:
        await core.cases.set_status(prop.case_id, "documents")
    return res.public()


@router.post("/api/proposals/{pid}/commit")
async def commit_now(pid: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """Skip the undo window: local tests and demos only (not in the contract), and never on someone else's card."""
    if not get_settings().is_local:
        raise api_error(404, "not_found", "not found")
    _citizen_must_act(await _proposal(pid, user), user)
    try:
        return (await core.guardian.commit_now(pid)).public()
    except PolicyViolation as pv:
        raise _conflict(pv) from pv


@router.get("/api/proposals/{pid}")
async def get_proposal(pid: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    return (await _proposal(pid, user)).public()


# ---------------------------------------------------------------- holds (M17)
class HoldNote(BaseModel):
    note: str


@router.post("/api/cases/{case_id}/clear-hold")
async def clear_hold(case_id: str, body: HoldNote, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    authorize(user, "clear_hold")
    case = await load_case(case_id, user, "clear_hold")
    if case.status != "on_hold_review":
        raise api_error(409, "not_on_hold", "this case is not on hold")
    if not body.note.strip():
        raise api_error(422, "note_required", "say why the hold is cleared")
    case = await core.checks.clear_hold(case_id, user, body.note.strip()[:1000])
    return await case_view(case, user)
