"""WhatsApp chat-export import (M11, contract section 5): upload -> background job -> review -> apply."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel

from app import consents
from app.api.common import load_case, load_client
from app.auth.deps import current_user
from app.auth.errors import api_error, not_found
from app.auth.policy import authorize
from app.auth.users import AuthUser
from app.config import get_settings
from app.core import core
from app.imports.whatsapp_export import public_import

router = APIRouter(tags=["imports"])


def _date(value: str | None, name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise api_error(422, "bad_date", f"{name} must be YYYY-MM-DD") from exc


def _truthy(value: str | bool | None) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes", "on"}


@router.post("/api/imports/whatsapp")
async def start_import(file: UploadFile = File(...), client_id: str = Form(...), date_from: str | None = Form(None),
                       date_to: str | None = Form(None), sender: str | None = Form(None),
                       consent_confirmed: str | None = Form(None),
                       user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    authorize(user, "wa_import")
    client = await load_client(client_id, user, "update")
    d_from, d_to = _date(date_from, "date_from"), _date(date_to, "date_to")
    if d_from and d_to and d_from > d_to:
        raise api_error(422, "bad_date_range", "date_from must be on or before date_to")
    s = get_settings()
    data = await file.read()
    if not data:
        raise api_error(422, "empty_file", "the file is empty")
    if len(data) > s.wa_import_max_mb * 1024 * 1024:
        raise api_error(422, "file_too_large", f"exports up to {s.wa_import_max_mb} MB")
    if not data.startswith(b"PK"):
        raise api_error(422, "not_a_zip", "upload the ZIP made by WhatsApp 'Export chat'")
    if _truthy(consent_confirmed):
        if not await consents.has_consent(core.repo, client.id, "wa_import"):
            await consents.record(core.repo, client.id, "wa_import", True, client.language or "en", "v1",
                                  None if user.legacy else user.id, user.actor)
    elif not await consents.has_consent(core.repo, client.id, "wa_import"):
        raise api_error(409, "consent_required", "confirm the client's consent to read their WhatsApp export")
    row = await core.imports.create(user, client.id, data, d_from, d_to, sender)
    await core.worker.enqueue("wa_import", {"import_id": row.id}, dedupe_key=f"wa_import:{row.id}")
    return {"id": row.id, "status": row.status}


async def _load(import_id: str, user: AuthUser, action: str = "read") -> Any:
    row = await core.imports.get(import_id)
    if row is None:
        raise not_found("import")
    await load_client(row.client_id, user, action)
    return row


@router.get("/api/imports/{import_id}")
async def get_import(import_id: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    return public_import(await _load(import_id, user))


class ApplyIn(BaseModel):
    item_ids: list[str]
    case_id: str | None = None
    scheme: str | None = None


@router.post("/api/imports/{import_id}/apply")
async def apply_import(import_id: str, body: ApplyIn, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    authorize(user, "wa_import")
    row = await _load(import_id, user, "update")
    if row.status != "ready":
        raise api_error(409, "import_not_ready", f"the import is {row.status}")
    if not body.item_ids:
        raise api_error(422, "no_items", "tick at least one item to apply")
    case = None
    if body.case_id:
        case = await load_case(body.case_id, user, "update")
        if case.client_id != row.client_id:
            raise api_error(422, "case_client_mismatch", "that case belongs to another client")
    return await core.imports.apply(row, user, body.item_ids, case, body.scheme)
