"""Conversations (M6): text and voice-note chat with the assistant, streamed as SSE (contract section 5)."""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.api.common import load_case, load_client, load_conversation, sse
from app.assistant.conversations import public_conversation, public_message
from app.assistant.i18n import detect_language
from app.assistant.tools import ToolContext
from app.auth.deps import current_user
from app.auth.errors import api_error
from app.auth.limits import Usage
from app.auth.users import AuthUser
from app.config import get_settings
from app.consents import has_consent
from app.core import core
from app.ids import new_id

router = APIRouter(tags=["conversations"])
AUDIO_TYPES = {"audio/m4a", "audio/mp4", "audio/x-m4a", "audio/aac", "audio/ogg", "audio/opus", "audio/webm",
               "audio/wav", "audio/x-wav", "audio/wave", "video/webm", "application/octet-stream"}
MAX_AUDIO = 10 * 1024 * 1024


class ConversationIn(BaseModel):
    client_id: str | None = None
    case_id: str | None = None


@router.post("/api/conversations")
async def create_conversation(body: ConversationIn, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    client_id, case_id = body.client_id, body.case_id
    if case_id:
        case = await load_case(case_id, user, "update")
        client_id = client_id or case.client_id
        if client_id and case.client_id and client_id != case.client_id:
            raise api_error(422, "case_client_mismatch", "that case belongs to another client")
    if not client_id and user.role == "citizen":
        client_id = user.self_client_id
    if not client_id and not case_id:
        raise api_error(422, "client_required", "client_id or case_id is required")
    if client_id:
        await load_client(client_id, user, "update")
    conv = await core.conversations.create(None if user.legacy else user.id, client_id, case_id)
    return public_conversation(conv)


@router.get("/api/conversations")
async def list_conversations(client_id: str = Query(...),
                             user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    await load_client(client_id, user)
    return [public_conversation(c) for c in await core.conversations.list(client_id)]


@router.get("/api/conversations/{conv_id}")
async def get_conversation(conv_id: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    conv, _ = await load_conversation(conv_id, user)
    return public_conversation(conv)


@router.get("/api/conversations/{conv_id}/messages")
async def list_messages(conv_id: str, after_seq: int = 0, limit: int = Query(500, le=1000),
                        user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    await load_conversation(conv_id, user)
    return [public_message(m) for m in await core.conversations.messages(conv_id, after_seq, limit)]


class MessageIn(BaseModel):
    text: str
    idempotency_key: str | None = None


def _streaming(events: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(events, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def _single(event: str, data: dict[str, Any]) -> AsyncIterator[str]:
    yield sse(event, data)


async def _precheck(conv: Any, client: Any, user: AuthUser, idempotency_key: str | None) -> AsyncIterator[str] | None:
    """Replay for a repeated idempotency key, the assist-consent gate and the daily quota. None = go ahead."""
    if idempotency_key:
        prior, reply = await core.conversations.by_key(conv.id, idempotency_key)
        if prior is not None:
            async def replay() -> AsyncIterator[str]:
                yield sse("user_message", public_message(prior))
                if reply is not None:
                    yield sse("done", {"message": public_message(reply), "replayed": True})
                else:
                    yield sse("error", {"code": "in_progress", "message": "this message is already being answered"})
            return replay()
    client_id = conv.client_id or (client.id if client is not None else None)
    if client_id and not await has_consent(core.repo, client_id, "assist"):
        return _single("error", {"code": "consent_required",
                                 "message": "record the 'assist' consent first (POST /api/consents)"})
    if not user.legacy:
        await Usage(core.repo).consume(user.id, "messages", 1, get_settings().quota_messages_per_day)
    return None


async def _abuse(user: AuthUser, text: str, conv: Any, client: Any) -> None:
    """Layer-3 signals on every chat message (injection / abuse keywords, message velocity) -> officer flags."""
    if core.abuse is not None:
        await core.abuse.on_message(user, text or "", conv.case_id, conv.client_id,
                                    client.district_id if client is not None else None)


def _context(conv: Any, client: Any, user: AuthUser, text: str) -> ToolContext:
    lang = (client.language if client is not None else None) or user.language or "en"

    async def case_changed(case_id: str) -> None:
        conv.case_id = case_id
        await core.conversations.update(conv.id, case_id=case_id)

    channel = "app" if user.role == "citizen" else "csc"
    return ToolContext(case_id=conv.case_id, user=user, role=user.role, channel=channel,
                       language=detect_language(text, lang), client_id=conv.client_id, conversation_id=conv.id,
                       case_changed=case_changed)


async def _turn(conv: Any, client: Any, user: AuthUser, user_msg: Any,
                first: list[tuple[str, dict[str, Any]]] | None = None) -> AsyncIterator[str]:
    for event, data in first or []:
        yield sse(event, data)
    yield sse("user_message", public_message(user_msg))
    ctx = _context(conv, client, user, user_msg.text or "")
    ctx.message_id = user_msg.id
    async for event, data in core.assistant.turn(ctx, conv, user_msg):
        yield sse(event, data)


@router.post("/api/conversations/{conv_id}/messages")
async def post_message(conv_id: str, body: MessageIn, user: AuthUser = Depends(current_user)) -> StreamingResponse:
    conv, client = await load_conversation(conv_id, user, "update")
    text = body.text.strip()
    if not text:
        raise api_error(422, "empty_message", "text is required")
    if len(text) > 4000:
        raise api_error(422, "message_too_long", "keep a message under 4000 characters")
    blocked = await _precheck(conv, client, user, body.idempotency_key)
    if blocked is not None:
        return _streaming(blocked)
    msg = await core.conversations.add(conv.id, "user", text, user_id=None if user.legacy else user.id,
                                       idempotency_key=body.idempotency_key)
    await _abuse(user, msg.text, conv, client)
    return _streaming(_turn(conv, client, user, msg))


@router.post("/api/conversations/{conv_id}/voice-note")
async def post_voice_note(conv_id: str, audio: UploadFile = File(...), idempotency_key: str | None = Form(None),
                          text_hint: str | None = Form(None),
                          user: AuthUser = Depends(current_user)) -> StreamingResponse:
    """Voice note -> transcript (Gemini Flash) -> the normal assistant turn. With VAKRITI_FAKE_LLM the transcript is
    the `text_hint` form field (tests and offline demos)."""
    conv, client = await load_conversation(conv_id, user, "update")
    data = await audio.read()
    if not data:
        raise api_error(422, "empty_audio", "the audio file is empty")
    if len(data) > MAX_AUDIO:
        raise api_error(422, "audio_too_large", "voice notes up to 10 MB")
    mime = (audio.content_type or "application/octet-stream").split(";")[0].lower()
    if mime not in AUDIO_TYPES:
        raise api_error(422, "bad_audio", "send m4a, opus, ogg, webm or wav audio")
    blocked = await _precheck(conv, client, user, idempotency_key)
    if blocked is not None:
        return _streaming(blocked)
    s = get_settings()
    if not user.legacy:
        await Usage(core.repo).consume(user.id, "voice_notes", 1, None)
    if core.assistant.llm_available():
        from app.assistant.agent import transcribe

        try:
            tr = await transcribe(data, "audio/ogg" if mime == "audio/opus" else mime, s)
        except Exception as exc:  # noqa: BLE001
            return _streaming(_single("error", {"code": "transcription_failed", "message": str(exc)[:200]}))
    else:
        hint = (text_hint or "").strip()
        if not hint:
            return _streaming(_single("error", {"code": "transcription_unavailable",
                                                "message": "voice notes need Gemini (or text_hint in offline mode)"}))
        tr = {"text": hint, "language": detect_language(hint, user.language)}
    uri = core.vault.put(f"conversations/{conv.id}/{new_id()}.audio", data, mime) if core.vault else None
    msg = await core.conversations.add(conv.id, "user", tr["text"], modality="voice_note",
                                       user_id=None if user.legacy else user.id, idempotency_key=idempotency_key,
                                       audio_uri=uri)
    await _abuse(user, msg.text, conv, client)
    return _streaming(_turn(conv, client, user, msg, first=[("transcript", tr)]))
