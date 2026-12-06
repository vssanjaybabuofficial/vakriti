"""Inbound webhooks: the demo portal's status webhook (HMAC) and Meta WhatsApp (signature when configured)."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from app.agents.portal_sync import verify_portal_signature
from app.auth.errors import api_error
from app.channels.whatsapp import verify_signature
from app.config import get_settings
from app.core import core
from app.events import bus
from app.security.secrets import secrets

log = logging.getLogger(__name__)
router = APIRouter(tags=["webhooks"])
_bg: set[asyncio.Task[Any]] = set()


def _spawn(coro: Any) -> None:
    t = asyncio.create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)


@router.post("/webhooks/portal")
async def portal_webhook(request: Request) -> dict[str, Any]:
    """X-Portal-Signature: sha256=<HMAC of the raw body with portal-webhook-secret>. Unsigned or wrong -> 401."""
    raw = await request.body()
    secret = secrets().get("portal_webhook_secret")
    if not verify_portal_signature(secret, raw, request.headers.get("x-portal-signature")):
        await core.repo.append_subject("security", "portal-webhook", "webhook_signature_rejected", "system",
                                       {"bytes": len(raw)})
        raise api_error(401, "bad_signature", "webhook signature missing or invalid")
    try:
        body = json.loads(raw or b"{}")
    except json.JSONDecodeError as exc:
        raise api_error(422, "bad_json", "body is not JSON") from exc
    ref, status = body.get("draft_ref"), body.get("status")
    if not ref or not status:
        raise api_error(422, "bad_event", "draft_ref and status are required")
    return await core.portal_sync.apply(str(ref), str(status), body.get("arn"), source="webhook",
                                        event=body.get("event"))


# ---------------------------------------------------------------- WhatsApp (Meta Cloud API)
@router.get("/webhooks/whatsapp")
async def wa_verify(request: Request) -> PlainTextResponse:
    q = request.query_params
    expected = secrets().get("whatsapp_verify_token") or get_settings().whatsapp_verify_token
    if expected and q.get("hub.verify_token") == expected:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise api_error(403, "forbidden", "verify token mismatch")


@router.post("/webhooks/whatsapp")
async def wa_inbound(request: Request) -> dict[str, Any]:
    raw = await request.body()
    app_secret = secrets().get("whatsapp_app_secret")
    if app_secret:
        if not verify_signature(app_secret, raw, request.headers.get("x-hub-signature-256")):
            raise api_error(401, "bad_signature", "X-Hub-Signature-256 missing or invalid")
    elif not get_settings().is_local:
        raise api_error(503, "not_configured", "whatsapp-app-secret is required outside local")
    try:
        body = json.loads(raw or b"{}")
    except json.JSONDecodeError as exc:
        raise api_error(422, "bad_json", "body is not JSON") from exc
    handled = 0
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                citizen = await _citizen_for_phone(m.get("from", ""))
                if citizen is not None:
                    if await _route_to_conversation(citizen, m):
                        handled += 1
                    continue
                case = await _case_for_phone(m.get("from", ""))  # prototype: a counter case with that phone
                if case is None:
                    continue
                if m.get("type") == "image":
                    try:
                        data, mime = await core.whatsapp.download_media(m["image"]["id"])
                    except LookupError:
                        continue
                    if case.client_id:
                        _spawn(core.documents.add(case, data, mime, None, "whatsapp", None))
                    else:
                        _spawn(core.supervisor.add_document(case.id, data, mime, None, "whatsapp"))
                elif m.get("type") == "text":
                    bus.publish(case.id, "whatsapp_in", {"body": m["text"]["body"]})
                handled += 1
    return {"handled": handled}


async def drain(timeout: float = 30.0) -> None:
    """Wait for background replies (tests and graceful shutdown)."""
    if _bg:
        await asyncio.wait(set(_bg), timeout=timeout)


# ---------------------------------------------------------------- inbound from a known citizen -> conversation
def _tail(phone: str) -> str:
    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else ""


async def _citizen_for_phone(phone: str) -> Any:
    from sqlalchemy import select

    from app.store.entities import User

    tail = _tail(phone)
    if not tail:
        return None
    async with core.repo.sessions() as s:
        rows = (await s.execute(select(User).where(User.role == "citizen", User.phone.like(f"%{tail}"))
                                .order_by(User.last_login_at.desc()))).scalars().all()
    return next((u for u in rows if _tail(u.phone or "") == tail), None)


async def _conversation_for(user: Any) -> Any:
    """The citizen's latest conversation when it was active within the WhatsApp window (24 h by default);
    otherwise a new one on the same client (and the latest conversation's case, if any)."""
    from datetime import timedelta

    from sqlalchemy import or_, select

    from app.store.entities import Conversation
    from app.store.models import utcnow

    client_id = user.self_client_id or await core.users.ensure_self_client(user.id)
    async with core.repo.sessions() as s:
        latest = (await s.execute(select(Conversation).where(or_(Conversation.client_id == client_id,
                                                                 Conversation.user_id == user.id))
                                  .order_by(Conversation.updated_at.desc()).limit(1))).scalar()
    if latest is not None:
        updated = latest.updated_at if latest.updated_at.tzinfo else latest.updated_at.replace(tzinfo=utcnow().tzinfo)
        if updated >= utcnow() - timedelta(hours=get_settings().wa_window_hours):
            return latest
    return await core.conversations.create(user.id, client_id, latest.case_id if latest is not None else None)


WA_TEXT = {
    "voice_offline": "(voice note: transcription unavailable offline)",
    "no_consent": "Thank you. Open the Vakriti app once and allow the assistant to help you, then message again.",
    "voice_ack": "We received your voice note. Please type your message so we can help you.",
    "doc_saved": "We received your document and added it to your application.",
    "doc_no_case": "We received your document. Tell us which service it is for, then send it again.",
    "media_missing": "We could not open that file. Please send it again.",
}


async def _route_to_conversation(row: Any, m: dict[str, Any]) -> bool:
    """Store a WhatsApp text / voice note / document from a known citizen in their conversation, then reply
    (simulated when the Cloud API is not configured). The Meta message id is the idempotency key, so a webhook
    retry never stores a message twice."""
    from app.assistant.agent import transcribe
    from app.consents import has_consent

    user = await core.users.get(row.id)
    if user is None or user.status != "active":
        return False
    kind, wamid = m.get("type"), str(m.get("id") or "")[:60]
    key = f"wa:{wamid}" if wamid else None
    conv = await _conversation_for(user)
    if key:
        prior, _ = await core.conversations.by_key(conv.id, key)
        if prior is not None:
            return True
    to = m.get("from") or user.phone
    reply_topic = conv.case_id or f"conversation:{conv.id}"
    text, modality, audio_uri, run_turn = "", "text", None, False
    notice: str | None = None
    if kind == "text":
        text, run_turn = str((m.get("text") or {}).get("body") or "").strip()[:4000], True
    elif kind in {"audio", "voice"}:
        media = m.get("audio") or m.get("voice") or {}
        modality = "voice_note"
        try:
            data, mime = await core.whatsapp.download_media(str(media.get("id")))
        except Exception:  # noqa: BLE001 - an unreadable media id must not fail the webhook
            log.warning("whatsapp voice note %s could not be downloaded", media.get("id"))
            data, mime = b"", ""
        if data:
            audio_uri = core.vault.put(f"conversations/{conv.id}/wa-{wamid or 'voice'}.audio", data, mime)
        if data and core.assistant.llm_available():
            try:
                tr = await transcribe(data, "audio/ogg" if "opus" in mime or "ogg" in mime else mime,
                                      get_settings())
                text, run_turn = tr["text"], bool(tr["text"])
            except Exception as exc:  # noqa: BLE001
                log.warning("whatsapp voice note transcription failed: %s", exc)
        if not text:
            text, notice = WA_TEXT["voice_offline"], WA_TEXT["voice_ack"]
    elif kind in {"image", "document"}:
        media = m.get(kind) or {}
        caption = str(media.get("caption") or media.get("filename") or "").strip()
        text = f"[{kind}] {caption}".strip()
        try:
            data, mime = await core.whatsapp.download_media(str(media.get("id")))
        except Exception:  # noqa: BLE001
            data, mime = b"", ""
        case = await core.repo.get_case(conv.case_id) if conv.case_id else None
        if not data:
            notice = WA_TEXT["media_missing"]
        elif case is not None and case.client_id:
            try:
                await core.documents.add(case, data, mime, None, "whatsapp", user.id)
                notice = WA_TEXT["doc_saved"]
            except ValueError as exc:
                notice = f"{WA_TEXT['media_missing']} ({str(exc)[:120]})"
        else:
            notice = WA_TEXT["doc_no_case"]
    else:
        return False
    if not text:
        return False
    msg = await core.conversations.add(conv.id, "user", text, modality=modality, user_id=user.id,
                                       idempotency_key=key, audio_uri=audio_uri)
    bus.publish(reply_topic, "whatsapp_in", {"conversation_id": conv.id, "type": kind})
    if core.abuse is not None and run_turn:
        await core.abuse.on_message(user, text, conv.case_id, conv.client_id)
    if run_turn and not await has_consent(core.repo, conv.client_id, "assist"):
        run_turn, notice = False, WA_TEXT["no_consent"]
    if run_turn:
        _spawn(_reply(conv.id, user, msg, to))
    elif notice:
        await core.conversations.add(conv.id, "assistant", notice, reply_to=msg.id)
        await core.whatsapp.send_text(reply_topic, to, notice)
    return True


async def _reply(conv_id: str, user: Any, msg: Any, to: str | None) -> None:
    """The normal assistant turn on the WhatsApp message; its final text goes back on WhatsApp (free-form: the
    citizen has just written, so the customer-service window is open)."""
    from app.api.conversations import _context

    try:
        conv = await core.conversations.get(conv_id)
        client = await core.cases.client(conv.client_id)
        ctx = _context(conv, client, user, msg.text or "")
        ctx.channel, ctx.message_id = "whatsapp", msg.id
        final = None
        async for event, data in core.assistant.turn(ctx, conv, msg):
            if event == "done":
                final = (data.get("message") or {}).get("text")
        conv = await core.conversations.get(conv_id)
        if final:
            await core.whatsapp.send_text(conv.case_id or f"conversation:{conv_id}", to, final)
    except Exception:
        log.exception("whatsapp reply failed for conversation %s", conv_id)


async def _case_for_phone(phone: str) -> Any:
    tail = phone[-10:]
    if not tail:
        return None
    for c in await core.repo.list_cases(500):
        if str((c.facts or {}).get("phone") or (c.facts or {}).get("mobile") or "")[-10:] == tail \
                and c.status not in {"closed", "completed", "rejected"}:
            return c
    return None


# ---------------------------------------------------------------- Twilio voice (IVR)
def twilio_signature(token: str, url: str, params: dict[str, str]) -> str:
    """X-Twilio-Signature: base64(HMAC-SHA1(auth token, full URL + each POST param name+value, sorted by name))."""
    import base64
    import hashlib
    import hmac

    data = url + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def _twiml(body: str) -> Response:
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>',
                    media_type="application/xml")


@router.post("/webhooks/twilio/voice")
async def twilio_voice(request: Request) -> Response:
    """TwiML for an incoming call: connect it to WS /ws/ivr. With secret `twilio-auth-token` configured the
    X-Twilio-Signature must match (checked against the request URL and VAKRITI_PUBLIC_API_URL + path); without
    it the endpoint only works locally."""
    import hmac
    from xml.sax.saxutils import quoteattr

    from app.runtime import kill_switch_active

    s = get_settings()
    form = {k: str(v) for k, v in (await request.form()).items()}
    token = secrets().get("twilio_auth_token")
    if token:
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        candidates = {str(request.url), s.public_api_url.rstrip("/") + path}
        given = request.headers.get("x-twilio-signature") or ""
        if not given or not any(hmac.compare_digest(twilio_signature(token, u, form), given) for u in candidates):
            await core.repo.append_subject("security", "twilio-webhook", "webhook_signature_rejected", "system",
                                           {"params": len(form)})
            raise api_error(401, "bad_signature", "X-Twilio-Signature missing or invalid")
    elif not s.is_local:
        raise api_error(503, "not_configured", "twilio-auth-token is required outside local")
    if kill_switch_active():
        return _twiml("<Say>Voice help is paused right now. Please use the Vakriti app or WhatsApp.</Say><Hangup/>")
    key = secrets().get("ivr_stream_key")
    base = s.public_api_url.rstrip("/").replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    url = f"{base}/ws/ivr" + (f"?key={key}" if key else "")
    param = f'<Parameter name="key" value={quoteattr(key)}/>' if key else ""
    return _twiml(f"<Connect><Stream url={quoteattr(url)}>{param}</Stream></Connect>")
