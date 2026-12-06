"""Identity: dev login, /api/me, devices (new-device notice), step-up OTP, data deletion."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from app.auth.deps import current_user, require_step_up
from app.auth.errors import api_error, forbidden
from app.auth.tokens import issue_dev_token
from app.auth.users import LANGS, AuthUser
from app.config import get_settings
from app.core import core
from app.store.entities import Client, Consent, Conversation, Device, Message, Notification, PortalLink
from app.store.models import Case, utcnow

router = APIRouter(tags=["identity"])

NEW_DEVICE = {
    "en": "New login on your Vakriti account. If this was not you, contact the e-Sevai centre. Portal access is "
          "paused for 24 hours.",
    "ta": "உங்கள் வக்ரிதி கணக்கில் புதிய உள்நுழைவு. இது நீங்கள் இல்லையென்றால் இ-சேவை மையத்தைத் தொடர்பு கொள்ளுங்கள். "
          "போர்ட்டல் அணுகல் 24 மணி நேரம் நிறுத்தப்பட்டுள்ளது.",
    "hi": "आपके वक्रिति खाते में नया लॉगिन। अगर यह आप नहीं थे तो ई-सेवा केंद्र से संपर्क करें। पोर्टल पहुँच 24 घंटे "
          "के लिए रोकी गई है।",
}


class DevLogin(BaseModel):
    role: str
    phone: str | None = None
    name: str | None = None
    email: str | None = None
    csc_id: str | None = None
    district_id: str | None = None
    language: str | None = None


@router.post("/api/dev/login")
async def dev_login(body: DevLogin) -> dict[str, Any]:
    """Public, dev mode only (VAKRITI_AUTH_MODE=dev, which requires VAKRITI_ENV=local)."""
    if get_settings().auth_mode_resolved() != "dev":
        raise api_error(404, "not_found", "dev login is disabled")
    user = await core.users.dev_login(body.model_dump())
    await core.repo.append_subject("user", user.id, "dev_login", user.actor, {"role": user.role},
                                   actor_user_id=user.id)
    return {"token": issue_dev_token(user), "user": user.public()}


@router.get("/api/me")
async def me(user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    return user.public()


class MePatch(BaseModel):
    name: str | None = None
    language: str | None = None


@router.patch("/api/me")
async def patch_me(body: MePatch, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    if body.name is not None:
        fields["name"] = body.name.strip()[:128]
    if body.language is not None:
        if body.language not in LANGS:
            raise api_error(422, "bad_language", "language must be en, ta or hi")
        fields["language"] = body.language
    if not fields or user.legacy:
        return user.public()
    updated = await core.users.update(user.id, **fields)
    if user.self_client_id:
        async with core.repo.sessions() as s:
            client = await s.get(Client, user.self_client_id)
            if client is not None:
                if "language" in fields:
                    client.language = fields["language"]
                if fields.get("name"):
                    client.name = fields["name"]
                await s.commit()
    return updated.public()


class DeviceIn(BaseModel):
    push_token: str
    platform: str = "android"


@router.post("/api/me/devices")
async def add_device(body: DeviceIn, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """Register a push token. A token never seen for this account (when it already has one) counts as a new-device
    login: the user is told in-app/push/WhatsApp and portal links are paused for 24 h (SIM-swap protection)."""
    if not body.push_token.strip():
        raise api_error(422, "bad_token", "push_token is required")
    async with core.repo.sessions() as s:
        devices = list((await s.execute(select(Device).where(Device.user_id == user.id))).scalars())
        known = next((d for d in devices if d.push_token == body.push_token), None)
        if known is not None:
            known.last_seen_at = utcnow()
            await s.commit()
            return {"id": known.id, "new_device": False}
        dev = Device(user_id=user.id, push_token=body.push_token, platform=body.platform[:16], last_seen_at=utcnow())
        s.add(dev)
        await s.commit()
    new_device = bool(devices)
    paused = 0
    if new_device:
        s_ = get_settings()
        paused = await core.portal_links.pause_for_user(user.id, s_.portal_link_pause_hours)
        lang = user.language if user.language in NEW_DEVICE else "en"
        await core.notifier.notify(user.id, "new_device_login", "New login", NEW_DEVICE[lang],
                                   whatsapp_template=s_.whatsapp_template_status,
                                   whatsapp_params=["Vakriti", "-", "new login"], essential=True)
        await core.repo.append_subject("security", user.id, "new_device_login", user.actor,
                                       {"platform": body.platform, "portal_links_paused": paused},
                                       actor_user_id=user.id)
    return {"id": dev.id, "new_device": new_device, "portal_links_paused": paused}


class StepUp(BaseModel):
    otp_token: str


@router.post("/api/me/step-up")
async def step_up(body: StepUp, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """Fresh OTP for sensitive actions. Dev mode: the code 123456. Firebase mode: a Firebase ID token minted by a
    phone re-verification in the last 5 minutes for the same account."""
    s = get_settings()
    mode = s.auth_mode_resolved()
    ok = False
    if mode == "dev":
        ok = body.otp_token.strip() == s.dev_step_up_code
    elif mode == "firebase":
        import time

        from app.auth import firebase

        try:
            claims = await firebase.verify_id_token(body.otp_token)
            ok = claims.get("uid") == user.firebase_uid and time.time() - float(claims.get("auth_time", 0)) < 300
        except Exception:  # noqa: BLE001
            ok = False
    else:
        ok = True
    if not ok:
        await core.repo.append_subject("security", user.id, "step_up_failed", user.actor, {}, actor_user_id=user.id)
        raise forbidden("step_up_failed", "that code is not valid")
    if user.legacy:
        return {"step_up_until": None}
    until = await core.users.grant_step_up(user.id, s.step_up_minutes)
    await core.repo.append_subject("security", user.id, "step_up_granted", user.actor, {}, actor_user_id=user.id)
    return {"step_up_until": until.isoformat()}


@router.delete("/api/me")
async def delete_me(user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """Citizen data deletion (DPDP). Needs step-up. Audit events stay (masked, append-only)."""
    if user.role != "citizen":
        raise forbidden("forbidden", "only citizens can delete their own data here")
    require_step_up(user)
    removed: dict[str, int] = {}
    async with core.repo.sessions() as s:
        clients = list((await s.execute(select(Client).where(Client.owner_user_id == user.id))).scalars())
        client_ids = [c.id for c in clients]
    for cid in client_ids:
        for doc in await core.documents.for_client(cid):
            await core.documents.delete(doc, "user_deleted")
        for link in await core.portal_links.list(cid):
            if link.status == "active":
                await core.portal_links.revoke(link, user.id)
    async with core.repo.sessions() as s:
        convs = list((await s.execute(select(Conversation).where(Conversation.client_id.in_(client_ids))))
                     .scalars()) if client_ids else []
        for conv in convs:
            for m in (await s.execute(select(Message).where(Message.conversation_id == conv.id))).scalars():
                await s.delete(m)
            await s.delete(conv)
        removed["conversations"] = len(convs)
        for model in (Consent, PortalLink):
            for row in (await s.execute(select(model).where(model.client_id.in_(client_ids)))).scalars():
                await s.delete(row)
        for model in (Device, Notification):
            for row in (await s.execute(select(model).where(model.user_id == user.id))).scalars():
                await s.delete(row)
        cases = list((await s.execute(select(Case).where(Case.client_id.in_(client_ids)))).scalars()) \
            if client_ids else []
        for c in cases:
            c.facts, c.documents = {}, {}
        removed["cases_anonymised"] = len(cases)
        for c in clients:
            c.name, c.phone, c.profile, c.deleted_at = None, None, {}, utcnow()
        await s.commit()
    await core.users.update(user.id, status="deleted", name=None, phone=None, email=None)
    await core.repo.append_subject("user", user.id, "user_data_deleted", user.actor, removed, actor_user_id=user.id)
    return {"deleted": True, **removed}
