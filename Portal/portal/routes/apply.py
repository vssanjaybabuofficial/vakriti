"""Multi-step application forms, drafts and "My applications"."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import FormData, UploadFile

from ..forms import (
    ALLOWED_UPLOADS,
    MAX_UPLOAD_BYTES,
    SERVICES,
    Service,
    missing_items,
    normalize,
    sniff_upload,
    validate_value,
)
from ..lifecycle import clock_day, refresh
from ..models import Application, utcnow
from ..storage import make_storage
from ..web import DB, AnyViewer, Citizen, CsrfForm, PageError, State, Viewer, end_session, form_str, get_state, render

router = APIRouter()

DRAFT_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_draft_ref() -> str:
    return "DRF-" + "".join(secrets.choice(DRAFT_ALPHABET) for _ in range(8))


def get_service(code: str) -> Service:
    service = SERVICES.get(code.upper())
    if service is None:
        raise PageError(404, "Service not found", "There is no service with that code.", "page-error")
    return service


async def owned_app(db: AsyncSession, viewer: Viewer, draft_ref: str) -> Application:
    app = await db.scalar(select(Application).where(Application.draft_ref == draft_ref.upper()))
    if app is None or app.owner_id != viewer.user.id:
        raise PageError(404, "Application not found", "We could not find that application in your account.",
                        "page-error")
    return app


def actor(viewer: Viewer) -> str:
    return "delegate:vakriti" if viewer.is_delegate else "self"


def _render_step(request: Request, service: Service, step: int, app: Application | None, *,
                 values: dict[str, str] | None = None, errors: dict[str, str] | None = None,
                 saved: bool = False, status: int = 200) -> HTMLResponse:
    data = dict(app.data) if app else {}
    data.update(values or {})
    files = dict(app.files) if app else {}
    ctx = {
        "service": service,
        "step": service.step(step),
        "steps": service.steps,
        "app": app,
        "values": data,
        "files": files,
        "errors": errors or {},
        "saved": saved,
        "missing": missing_items(service, data, files) if step == 4 else [],
    }
    return render(request, "apply.html", ctx, status=status)


@router.get("/services/{code}/apply", response_class=HTMLResponse)
async def apply_get(request: Request, code: str, db: DB, viewer: AnyViewer, draft: str = "", step: int = 1,
                    saved: int = 0) -> Response:
    service = get_service(code)
    if service.code != code:
        return RedirectResponse(f"/services/{service.code}/apply", status_code=303)
    app = await owned_app(db, viewer, draft) if draft else None
    if app is not None and app.service_code != service.code:
        raise PageError(404, "Application not found", "This draft belongs to a different service.", "page-error")
    if app is not None and app.state != "draft":
        return RedirectResponse(f"/my/applications/{app.draft_ref}", status_code=303)
    step = max(1, min(step, 4)) if app else 1

    state = get_state(request)
    if state.settings.is_local and step > 1 and state.chaos.roll("expire"):
        state.chaos.stats["expire"] += 1
        response = render(request, "error.html", {
            "title": "Session expired", "element_id": "session-expired",
            "message": "Your session has expired. Please log in again. Your saved draft is safe in My applications.",
        }, status=440)
        await end_session(request, db, response)
        return response
    return _render_step(request, service, step, app, saved=bool(saved))


async def _read_uploads(form: FormData, service: Service, step_fields: list) -> tuple[dict, dict[str, str]]:
    uploads: dict[str, tuple[bytes, str, str]] = {}
    errors: dict[str, str] = {}
    for f in step_fields:
        item = form.get(f.name)
        if not isinstance(item, UploadFile) or not item.filename:
            continue
        content = await item.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            errors[f.name] = f"{f.label}: the file is larger than 200 KB. Please upload a smaller file."
            continue
        if not content:
            errors[f.name] = f"{f.label}: the file is empty."
            continue
        mime = sniff_upload(content)
        if mime is None or mime not in ALLOWED_UPLOADS:
            errors[f.name] = f"{f.label}: only PDF, JPEG or PNG files are allowed."
            continue
        uploads[f.name] = (content, mime, item.filename[-80:])
    return uploads, errors


@router.post("/services/{code}/apply", response_class=HTMLResponse)
async def apply_post(request: Request, code: str, db: DB, state: State, viewer: AnyViewer,
                     form: CsrfForm) -> Response:
    service = get_service(code)
    action = form_str(form, "action") or "next"
    try:
        step_no = max(1, min(int(form_str(form, "step") or "1"), 4))
    except ValueError:
        step_no = 1
    draft_ref = form_str(form, "draft_ref")
    app = await owned_app(db, viewer, draft_ref) if draft_ref else None
    if app is not None and (app.state != "draft" or app.service_code != service.code):
        return RedirectResponse(f"/my/applications/{app.draft_ref}", status_code=303)

    step = service.step(step_no)
    data_fields = [f for f in step.fields if f.type != "file"]
    file_fields = [f for f in step.fields if f.type == "file"]
    merged = dict(app.data) if app else {}
    values: dict[str, str] = {}
    for f in data_fields:
        raw = form.get(f.name)
        values[f.name] = normalize(f, raw if isinstance(raw, str) else "")
    merged.update(values)

    if action == "back":
        if app is not None and values:
            app.data = merged
            app.updated_at = utcnow()
            app.updated_by = actor(viewer)
            await db.commit()
        target = max(1, step_no - 1)
        if app is None:
            return RedirectResponse(f"/services/{service.code}/apply", status_code=303)
        return RedirectResponse(f"/services/{service.code}/apply?draft={app.draft_ref}&step={target}", status_code=303)

    if action not in ("next", "save"):
        raise PageError(400, "Unknown action", "That button is not available here.")

    errors: dict[str, str] = {}
    for f in data_fields:
        if action == "save" and not values[f.name]:
            continue  # drafts may be incomplete
        message = validate_value(f, values[f.name], merged)
        if message:
            errors[f.name] = message
    uploads, upload_errors = await _read_uploads(form, service, file_fields)
    errors.update(upload_errors)
    if action == "next" and not upload_errors:
        have = set(app.files) if app else set()
        for f in file_fields:
            if f.required and f.name not in uploads and f.name not in have:
                errors[f.name] = f"{f.label}: please upload this document."
    if errors:
        return _render_step(request, service, step_no, app, values=values, errors=errors, status=422)

    if app is None:
        app = Application(
            draft_ref=new_draft_ref(), service_code=service.code, owner_id=viewer.user.id, data={}, files={},
            fee_amount=service.fee, created_by=actor(viewer), status="draft", state="draft", status_history=[],
        )
        while await db.scalar(select(Application.id).where(Application.draft_ref == app.draft_ref)):
            app.draft_ref = new_draft_ref()
        db.add(app)
    files = dict(app.files or {})
    storage = make_storage(state.settings)
    for name, (content, mime, filename) in uploads.items():
        key = await storage.save(app.draft_ref, name, content, ALLOWED_UPLOADS[mime])
        files[name] = {"filename": filename, "size": len(content), "content_type": mime, "key": key}
    app.data = merged
    app.files = files
    app.last_step = max(app.last_step or 1, step_no + (1 if action == "next" else 0))
    app.updated_at = utcnow()
    app.updated_by = actor(viewer)
    await db.commit()

    target = min(step_no + 1, 4) if action == "next" else step_no
    return RedirectResponse(f"/services/{service.code}/apply?draft={app.draft_ref}&step={target}&saved=1",
                            status_code=303)


@router.get("/my", response_class=HTMLResponse)
async def my_applications(request: Request, db: DB, state: State, viewer: AnyViewer) -> HTMLResponse:
    apps = (await db.scalars(
        select(Application).where(Application.owner_id == viewer.user.id).order_by(Application.updated_at.desc())
    )).all()
    await refresh(db, state, [a for a in apps if a.state == "submitted"])
    return render(request, "my.html", {"apps": apps})


@router.get("/my/applications/{draft_ref}", response_class=HTMLResponse)
async def application_detail(request: Request, draft_ref: str, db: DB, state: State, viewer: AnyViewer,
                             paid: int = 0, responded: int = 0) -> HTMLResponse:
    app = await owned_app(db, viewer, draft_ref)
    await refresh(db, state, [app])
    service = SERVICES[app.service_code]
    return render(request, "application.html", {
        "app": app, "service": service, "missing": missing_items(service, app.data, app.files),
        "paid": bool(paid), "responded": bool(responded),
    })


@router.post("/my/applications/{draft_ref}/respond", response_class=HTMLResponse)
async def respond_query(request: Request, draft_ref: str, db: DB, state: State, viewer: Citizen,
                        form: CsrfForm) -> Response:
    app = await owned_app(db, viewer, draft_ref)
    await refresh(db, state, [app])
    if app.status != "query_raised":
        raise PageError(409, "No open query", "There is no open query on this application.")
    text = form_str(form, "query_response")
    if not 5 <= len(text) <= 1000:
        service = SERVICES[app.service_code]
        return render(request, "application.html", {
            "app": app, "service": service, "missing": [],
            "error": "Your Reply: please write at least 5 characters (maximum 1000).",
        }, status=422)
    app.query_response = text
    app.query_responded_day = await clock_day(db)
    app.updated_at = utcnow()
    await db.commit()
    await refresh(db, state, [app])
    return RedirectResponse(f"/my/applications/{app.draft_ref}?responded=1", status_code=303)
