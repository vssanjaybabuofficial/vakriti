"""Vakriti voice gateway + case API (Cloud Run).

Vakriti 2.0: every endpoint is authenticated (Firebase ID token, or a dev token when VAKRITI_AUTH_MODE=dev) and
scoped by role (app/auth/policy.py). VAKRITI_AUTH_MODE=none (local only) restores the prototype's open API.
The prototype endpoints are kept at their paths; the 2.0 routers live in app/api/."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import cases as cases_api
from app.api import (
    clients,
    conversations,
    hitl_notify,
    identity,
    imports,
    officer,
    portal_links,
    reference,
    schemes,
    tasks,
    webhooks,
)
from app.api.common import load_case, load_conversation
from app.auth.deps import current_user, record_denial, require_role, require_staff, ws_authenticate
from app.auth.errors import api_error
from app.auth.policy import allowed
from app.auth.users import AuthUser
from app.bootstrap import build_services
from app.channels import ivr
from app.config import get_settings
from app.core import core
from app.events import bus
from app.guardian.guardian import PolicyViolation
from app.harness.chariot import AUTHORITY, ledger
from app.runtime import kill_switch_active
from app.security.secrets import audit_env_file, secrets
from app.store.repo import Repo
from app.telemetry.latency import latency, setup_tracing
from app.voice.bridge import LiveCaseSession

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("vakriti")


class Services:
    """Prototype handle names, kept as aliases of `app.core.core` for older scripts."""

    sessions: dict[str, LiveCaseSession]

    def __getattr__(self, name: str) -> Any:
        return getattr(core, name)


MAX_UPLOAD = 20 * 1024 * 1024
svc = Services()
svc.sessions = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    s.auth_mode_resolved()  # fail fast: dev/none auth outside VAKRITI_ENV=local is refused
    audit_env_file(".env")  # warn loudly if a secret was left in .env instead of Secret Manager
    setup_tracing(s.gcp_project if s.use_vertex else None)
    repo = Repo(s.database_url_resolved())
    await repo.init()
    await build_services(s, repo)
    log.info("auth mode %s, worker mode %s, portal mode %s, schemes %s", s.auth_mode_resolved(),
             s.worker_mode_resolved(), s.portal_mode, ",".join(core.registry.public_codes))
    yield
    if core.worker is not None:
        await core.worker.drain(5)
    await repo.close()


app = FastAPI(title="Vakriti", lifespan=lifespan)
_s = get_settings()
_open = _s.auth_mode_resolved() == "none"
app.add_middleware(CORSMiddleware, allow_origins=["*"] if _open else _s.origins(), allow_credentials=not _open,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(StarletteHTTPException)
async def http_errors(request: Request, exc: StarletteHTTPException):
    """403/404 on someone else's ids are recorded; many of them flag the account for id probing (M18)."""
    if exc.status_code in (403, 404) and request.url.path.startswith("/api/"):
        await record_denial(request, exc.status_code)
    return await http_exception_handler(request, exc)


for r in (identity.router, schemes.router, clients.router, conversations.router, cases_api.router,
          portal_links.router, hitl_notify.router, imports.router, officer.router, officer.admin_router,
          reference.router, webhooks.router, tasks.router):
    app.include_router(r)

staff = Depends(require_staff())
admin = Depends(require_role("platform_admin"))  # cross-tenant console data: platform admins only


# ---------------------------------------------------------------- health / metrics
@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/metrics", dependencies=[admin])
async def metrics() -> dict[str, Any]:
    cases = await core.repo.list_cases(1000)
    human = {"field_typed", "affidavit_approved", "otp_entered", "readback_corrected", "write_undone"}
    automated = total = checkpoints = 0
    for c in cases[:200]:
        for e in await core.repo.events(c.id):
            if e.kind.startswith(("facts_", "eligibility_", "document_", "readback_", "write_", "application_",
                                  "status_", "receipt_", "affidavit_", "field_", "otp_")):
                total += 1
                failed = ((e.kind == "document_checked" and e.payload.get("status") != "verified")
                          or (e.kind == "facts_extracted" and e.payload.get("harness", {}).get("level") != "commit"))
                if e.kind in human:
                    checkpoints += 1
                elif not failed:  # a step that escalated or never ran is not automation
                    automated += 1
    return {
        "cases_total": len(cases),
        "cases_submitted": sum(1 for c in cases if c.arn),
        "steps_automated_pct": round(100 * automated / total, 1) if total else None,
        "human_checkpoints": checkpoints,
        "latency": latency.summary(),
        "outcomes": ledger.summary(),  # O of CHARIOT: per agent/action commit rate and attempts
    }


# ---------------------------------------------------------------- CHARIOT: trace, memory, authority
@app.get("/api/cases/{case_id}/trace", dependencies=[staff])
async def case_trace(case_id: str, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """I + T: every harness step for a case — who acted, under what authority, on what context, each
    attempt's reason, the recovery taken and the final outcome. Backed by the hash-chained audit log."""
    await load_case(case_id, user)
    steps = [e.payload | {"seq": e.seq} for e in await core.repo.events(case_id) if e.kind == "harness_step"]
    return {"chain_valid": await core.repo.verify_chain(case_id), "steps": steps,
            "episodes": await core.memory.episodes(case_id=case_id, limit=100)}


@app.get("/api/memory/semantic", dependencies=[admin])
async def memory_semantic(q: str = Query(..., min_length=2), namespace: str | None = None) -> list[dict[str, Any]]:
    return await core.memory.recall(q, [namespace] if namespace else None, k=20)


@app.get("/api/memory/episodes", dependencies=[staff])
async def memory_episodes(case_id: str | None = None, agent: str | None = None,
                          limit: int = Query(50, le=500),
                          user: AuthUser = Depends(current_user)) -> list[dict[str, Any]]:
    """One case's episodes for anyone who may read that case; the unfiltered list (all tenants) for admins."""
    if case_id:
        await load_case(case_id, user)
    elif not (user.legacy or user.role == "platform_admin"):
        raise api_error(403, "forbidden", "give a case_id (the full list is for platform admins)")
    return await core.memory.episodes(case_id=case_id, agent=agent, limit=limit)


@app.get("/api/memory/procedures", dependencies=[admin])
async def memory_procedures(skill: str | None = None) -> list[dict[str, Any]]:
    return await core.memory.procedures(skill)


@app.get("/api/authority", dependencies=[admin])
async def authority() -> dict[str, list[str]]:
    return {agent: sorted(actions) for agent, actions in AUTHORITY.items()}


# ---------------------------------------------------------------- prototype console: tools + transcript
class ToolCall(BaseModel):
    name: str
    args: dict[str, Any] = {}


def _session(case_id: str, user: AuthUser) -> LiveCaseSession:
    return svc.sessions.get(case_id) or LiveCaseSession(core.supervisor, case_id, _noop_bytes, _noop_json,
                                                        router=core.router, user=user)


@app.post("/api/cases/{case_id}/tool")
async def call_tool(case_id: str, body: ToolCall, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """Text-mode / test access to the prototype voice concierge tools (prototype cases only: a 2.0 case uses
    /api/conversations, whose tools validate facts and save only drafts)."""
    _prototype_only(await load_case(case_id, user, "update"))
    try:
        return await _session(case_id, user).call_tool(body.name, body.args)
    except PolicyViolation as pv:
        raise HTTPException(409, {"code": pv.code, "message": str(pv)}) from pv


class TranscriptLine(BaseModel):
    speaker: str = "citizen"
    text: str


@app.post("/api/cases/{case_id}/transcript")
async def add_transcript(case_id: str, line: TranscriptLine, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """Text fallback / eval replay: append an utterance without audio (prototype cases only)."""
    _prototype_only(await load_case(case_id, user, "update"))
    sess = svc.sessions.setdefault(case_id, _session(case_id, user))
    await sess.record_line(line.speaker, line.text)  # also stored in the case conversation (modality "live")
    return {"lines": len(sess.transcript)}


def _prototype_only(case: Any) -> None:
    if case.client_id is not None:
        raise api_error(409, "use_assistant", "this case uses /api/conversations")


async def _noop_bytes(_: bytes) -> None: ...
async def _noop_json(_: dict[str, Any]) -> None: ...


# ---------------------------------------------------------------- tracking (prototype demo clock)
@app.post("/api/tracking/skip", dependencies=[admin])
async def skip_ahead(days: float = Query(7)) -> dict[str, Any]:
    """Demo clock (moves every tenant's tracker clock): local only, platform admins only."""
    if not get_settings().is_local:
        raise api_error(404, "not_found", "not found")
    return {"results": await core.tracker.skip_ahead(days), "now": core.tracker.clock.now().isoformat()}


@app.post("/api/cases/{case_id}/whatsapp-sim")
async def whatsapp_sim(case_id: str, file: UploadFile = File(...),
                       user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    """Simulated WhatsApp photo (when Meta credentials are not configured): local only, 20 MB like uploads."""
    if not get_settings().is_local:
        raise api_error(404, "not_found", "not found")
    case = await load_case(case_id, user, "update")
    data = await file.read(MAX_UPLOAD + 1)
    if not data:
        raise api_error(422, "empty_file", "the file is empty")
    if len(data) > MAX_UPLOAD:
        raise api_error(422, "file_too_large", "upload files up to 20 MB (they are compressed to 200 KB)")
    bus.publish(case_id, "whatsapp_in", {"body": f"[photo] {file.filename}"})
    if case.client_id:
        try:
            return await core.documents.add(case, data, file.content_type, None, "whatsapp",
                                            None if user.legacy else user.id)
        except ValueError as exc:
            raise api_error(422, "bad_document", str(exc)) from exc
    return await core.supervisor.add_document(case_id, data, file.content_type or "image/jpeg", None, "whatsapp")


# ---------------------------------------------------------------- websockets (first frame = auth)
async def _topic_allowed(user: AuthUser, topic: str) -> bool:
    if user.legacy or user.role == "platform_admin":
        return True
    if topic == "*":
        return False
    if topic.startswith("user:"):
        return topic.removeprefix("user:") == user.id
    try:
        if topic.startswith("conversation:"):
            await load_conversation(topic.removeprefix("conversation:"), user)
            return True
        case = await core.repo.get_case(topic)
    except HTTPException:
        return False
    return case is not None and allowed(user, "read", case)


def _frame_visible(user: AuthUser, kind: str | None, data: dict[str, Any]) -> bool:
    """Citizens get only their own checkpoints: staff checkpoints (holds carry the risk reasons) stay hidden, as
    in REST /api/hitl."""
    if user.legacy or user.role != "citizen":
        return True
    if kind == "hitl_open":
        return data.get("audience") == "citizen"
    return True


@app.websocket("/ws/events/{topic}")
async def ws_events(ws: WebSocket, topic: str) -> None:
    user = await ws_authenticate(ws)
    if user is None:
        return
    if not await _topic_allowed(user, topic):
        await ws.close(code=4403)
        return
    q = bus.subscribe(topic)

    async def pump() -> None:
        if topic != "*" and not topic.startswith(("user:", "conversation:")):
            for r in core.hitl.pending(topic):
                if _frame_visible(user, "hitl_open", r.public()):
                    await ws.send_json({"type": "hitl_open", "topic": topic, "data": r.public()})
        while True:
            msg = await q.get()
            if _frame_visible(user, msg.get("type"), msg.get("data") or {}):
                await ws.send_json(msg)

    async def watch() -> None:  # notice the client leaving even when no event is flowing
        while (await ws.receive()).get("type") != "websocket.disconnect":
            pass

    tasks = [asyncio.create_task(pump()), asyncio.create_task(watch())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError, Exception):
                await t
        bus.unsubscribe(topic, q)


@app.websocket("/ws/voice/{case_id}")
async def ws_voice(ws: WebSocket, case_id: str) -> None:
    user = await ws_authenticate(ws)
    if user is None:
        return
    if kill_switch_active():
        await ws.send_json({"type": "error", "code": "live_paused", "message": "live voice is paused; use chat"})
        await ws.close(code=4503)
        return
    case = await core.repo.get_case(case_id)
    if case is None:
        await ws.close(code=4404)
        return
    if not allowed(user, "update", case):
        await record_denial_ws(user, f"/ws/voice/{case_id}")
        await ws.close(code=4403)
        return
    session = LiveCaseSession(core.supervisor, case_id, ws.send_bytes, ws.send_json, router=core.router, user=user)
    prior = svc.sessions.get(case_id)
    if prior:
        session.transcript = prior.transcript
    svc.sessions[case_id] = session
    runner = asyncio.create_task(session.run())
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if (data := msg.get("bytes")) is not None:
                await session.push_audio(data)
            elif (text := msg.get("text")) is not None:
                payload = json.loads(text)
                if payload.get("type") == "vad":
                    session.mark_vad(bool(payload.get("speech")))
                elif payload.get("type") == "text":
                    await session.send_text(payload["text"])
    except WebSocketDisconnect:
        pass
    finally:
        session.close()
        runner.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await runner


async def record_denial_ws(user: AuthUser, path: str) -> None:
    from app.auth.deps import probes

    await probes.denied(core.repo, user.id, path, 403)


@app.websocket("/ws/ivr")
async def ws_ivr(ws: WebSocket) -> None:
    """Twilio Media Streams compatible: {"event": "start"|"media"|"stop", ...}. Each call opens a new case.
    Twilio cannot send an auth frame, so the stream URL carries `?key=<ivr-stream-key>` (except AUTH_MODE=none).
    The TwiML webhook that hands out this URL (POST /webhooks/twilio/voice) checks X-Twilio-Signature when the
    `twilio-auth-token` secret is configured."""
    s = get_settings()
    if s.auth_mode_resolved() != "none":
        expected = secrets().get("ivr_stream_key")
        if not expected or ws.query_params.get("key") != expected:
            await ws.accept()
            await ws.close(code=4401)
            return
    if kill_switch_active():
        await ws.accept()
        await ws.close(code=4503)
        return
    await ws.accept()
    case = await core.repo.create_case(csc_id="IVR")
    stream_sid: dict[str, str] = {}

    async def to_caller(pcm24k: bytes) -> None:
        if sid := stream_sid.get("sid"):
            await ws.send_json({"event": "media", "streamSid": sid, "media": {"payload": ivr.pcm24k_to_outbound(pcm24k)}})

    async def control(msg: dict[str, Any]) -> None:
        if msg.get("type") == "interrupted" and (sid := stream_sid.get("sid")):
            await ws.send_json({"event": "clear", "streamSid": sid})  # barge-in on the phone line

    session = LiveCaseSession(core.supervisor, case.id, to_caller, control, router=core.router)
    svc.sessions[case.id] = session
    runner = asyncio.create_task(session.run())
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("event") == "start":
                stream_sid["sid"] = msg["start"]["streamSid"]
                await core.repo.append(case.id, "ivr_call_started", "system", {"channel": "ivr"})
            elif msg.get("event") == "media":
                await session.push_audio(ivr.inbound_to_pcm16k(msg["media"]["payload"]))
            elif msg.get("event") == "stop":
                break
    except WebSocketDisconnect:
        pass
    finally:
        session.close()
        runner.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await runner


# ---------------------------------------------------------------- console static build
_console = Path(__file__).resolve().parents[2] / "Frontend" / "dist"
if _console.exists():
    app.mount("/assets", StaticFiles(directory=_console / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        return FileResponse(_console / "index.html")
