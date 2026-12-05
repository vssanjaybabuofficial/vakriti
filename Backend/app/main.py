"""Vakriti voice gateway + case API (Cloud Run)."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.agents import adk_app
from app.agents.portal import CmchisPortalAgent
from app.agents.supervisor import Supervisor
from app.agents.tracking import Tracker
from app.channels import ivr
from app.channels.whatsapp import WhatsApp
from app.config import get_settings
from app.docs.vault import Vault
from app.events import bus
from app.guardian.guardian import Guardian, PolicyViolation
from app.harness import loop as harness
from app.harness.chariot import AUTHORITY, ledger
from app.hitl import hitl
from app.memory.seed import seed_semantic
from app.memory.store import MemoryStore
from app.security.secrets import audit_env_file
from app.store.analytics import BigQueryExporter
from app.store.repo import Repo
from app.telemetry.latency import latency, setup_tracing
from app.voice.bridge import LiveCaseSession

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("vakriti")


class Services:
    repo: Repo
    guardian: Guardian
    supervisor: Supervisor
    tracker: Tracker
    memory: MemoryStore
    whatsapp: WhatsApp
    sessions: dict[str, LiveCaseSession]


svc = Services()


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    audit_env_file(".env")  # warn loudly if a secret was left in .env instead of Secret Manager
    setup_tracing(s.gcp_project if s.use_vertex else None)
    svc.repo = Repo(s.database_url_resolved())
    await svc.repo.init()
    svc.memory = MemoryStore(svc.repo)
    log.info("semantic memory seeded with %d facts", await seed_semantic(svc.memory))
    harness.bind(svc.repo, svc.memory, s.harness_backoff_seconds)
    adk_app.bind_repo(svc.repo, svc.memory)
    vault = Vault()
    portal = CmchisPortalAgent(s.portal_base_url, vault, memory=svc.memory)
    svc.whatsapp = WhatsApp()
    svc.guardian = Guardian(svc.repo, s.undo_window_seconds)
    svc.tracker = Tracker(svc.repo, portal, hitl, s, svc.whatsapp, memory=svc.memory)
    svc.supervisor = Supervisor(svc.repo, svc.guardian, hitl, vault, s, portal, svc.tracker, memory=svc.memory)
    svc.sessions = {}
    yield
    await svc.repo.close()


app = FastAPI(title="Vakriti", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------------------------------------------------------------- health / metrics
@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/metrics")
async def metrics() -> dict[str, Any]:
    cases = await svc.repo.list_cases(1000)
    human = {"field_typed", "affidavit_approved", "otp_entered", "readback_corrected", "write_undone"}
    automated = total = checkpoints = 0
    for c in cases[:200]:
        for e in await svc.repo.events(c.id):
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
@app.get("/api/cases/{case_id}/trace")
async def case_trace(case_id: str) -> dict[str, Any]:
    """I + T: every harness step for a case — who acted, under what authority, on what context, each
    attempt's reason, the recovery taken and the final outcome. Backed by the hash-chained audit log."""
    if not await svc.repo.get_case(case_id):
        raise HTTPException(404)
    steps = [e.payload | {"seq": e.seq} for e in await svc.repo.events(case_id) if e.kind == "harness_step"]
    return {"chain_valid": await svc.repo.verify_chain(case_id), "steps": steps,
            "episodes": await svc.memory.episodes(case_id=case_id, limit=100)}


@app.get("/api/memory/semantic")
async def memory_semantic(q: str = Query(..., min_length=2), namespace: str | None = None) -> list[dict[str, Any]]:
    return await svc.memory.recall(q, [namespace] if namespace else None, k=20)


@app.get("/api/memory/episodes")
async def memory_episodes(case_id: str | None = None, agent: str | None = None,
                          limit: int = Query(50, le=500)) -> list[dict[str, Any]]:
    return await svc.memory.episodes(case_id=case_id, agent=agent, limit=limit)


@app.get("/api/memory/procedures")
async def memory_procedures(skill: str | None = None) -> list[dict[str, Any]]:
    return await svc.memory.procedures(skill)


@app.get("/api/authority")
async def authority() -> dict[str, list[str]]:
    return {agent: sorted(actions) for agent, actions in AUTHORITY.items()}


# ---------------------------------------------------------------- cases
@app.post("/api/cases")
async def create_case() -> dict[str, Any]:
    case = await svc.repo.create_case()
    return await svc.supervisor.get_case_status(case.id)


@app.get("/api/cases")
async def list_cases() -> list[dict[str, Any]]:
    return [{"id": c.id, "status": c.status, "scheme": c.scheme, "arn": c.arn,
             "beneficiary": c.facts.get("beneficiary_name"), "created_at": c.created_at.isoformat()}
            for c in await svc.repo.list_cases()]


@app.get("/api/cases/{case_id}")
async def get_case(case_id: str) -> dict[str, Any]:
    if not await svc.repo.get_case(case_id):
        raise HTTPException(404)
    return await svc.supervisor.get_case_status(case_id)


@app.get("/api/cases/{case_id}/events")
async def case_events(case_id: str) -> dict[str, Any]:
    events = await svc.repo.events(case_id)
    return {"chain_valid": await svc.repo.verify_chain(case_id),
            "events": [{"seq": e.seq, "ts": e.ts.isoformat(), "kind": e.kind, "actor": e.actor, "payload": e.payload}
                       for e in events]}


@app.post("/api/cases/{case_id}/documents")
async def upload_document(case_id: str, file: UploadFile = File(...), doc_type: str | None = Form(None)) -> dict[str, Any]:
    data = await file.read()
    return await svc.supervisor.add_document(case_id, data, file.content_type or "image/jpeg", doc_type, "counter")


class ToolCall(BaseModel):
    name: str
    args: dict[str, Any] = {}


@app.post("/api/cases/{case_id}/tool")
async def call_tool(case_id: str, body: ToolCall) -> dict[str, Any]:
    """Text-mode / test access to the same tools the voice concierge calls."""
    sess = svc.sessions.get(case_id) or LiveCaseSession(svc.supervisor, case_id, _noop_bytes, _noop_json)
    try:
        return await sess.call_tool(body.name, body.args)
    except PolicyViolation as pv:
        raise HTTPException(409, {"code": pv.code, "message": str(pv)}) from pv


class TranscriptLine(BaseModel):
    speaker: str = "citizen"
    text: str


@app.post("/api/cases/{case_id}/transcript")
async def add_transcript(case_id: str, line: TranscriptLine) -> dict[str, Any]:
    """Text fallback / eval replay: append an utterance without audio."""
    sess = svc.sessions.setdefault(case_id, LiveCaseSession(svc.supervisor, case_id, _noop_bytes, _noop_json))
    sess.transcript.append((line.speaker, line.text))
    bus.publish(case_id, "transcript", {"speaker": line.speaker, "text": line.text})
    return {"lines": len(sess.transcript)}


async def _noop_bytes(_: bytes) -> None: ...
async def _noop_json(_: dict[str, Any]) -> None: ...


# ---------------------------------------------------------------- HITL + guardian
@app.get("/api/hitl")
async def hitl_pending(case_id: str | None = None) -> list[dict[str, Any]]:
    return [r.public() for r in hitl.pending(case_id)]


@app.post("/api/hitl/{req_id}")
async def hitl_resolve(req_id: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        req = hitl.resolve(req_id, body)
    except KeyError as e:
        raise HTTPException(404, "no such checkpoint") from e
    await svc.repo.append(req.case_id, f"hitl_{req.kind.value}", "operator",
                          {k: v for k, v in body.items() if k != "text"})
    return {"ok": True}


@app.post("/api/proposals/{pid}/undo")
async def undo(pid: str) -> dict[str, Any]:
    try:
        return (await svc.guardian.undo(pid)).public()
    except (KeyError, PolicyViolation) as e:
        raise HTTPException(409, str(e)) from e


@app.post("/api/proposals/{pid}/commit")
async def commit_now(pid: str) -> dict[str, Any]:
    try:
        return (await svc.guardian.commit_now(pid)).public()
    except (KeyError, PolicyViolation) as e:
        raise HTTPException(409, str(e)) from e


@app.post("/api/proposals/{pid}/confirm")
async def operator_confirm(pid: str, body: dict[str, Any]) -> dict[str, Any]:
    prop = svc.guardian.get(pid)
    return await svc.supervisor.confirm_read_back(prop.case_id, pid, bool(body.get("confirmed", True)),
                                                  body.get("corrections"))


# ---------------------------------------------------------------- tracking
@app.post("/api/tracking/skip")
async def skip_ahead(days: float = Query(7)) -> dict[str, Any]:
    return {"results": await svc.tracker.skip_ahead(days), "now": svc.tracker.clock.now().isoformat()}


@app.post("/tasks/track")
async def track_task(request: Request) -> dict[str, Any]:
    """Cloud Scheduler -> Pub/Sub push target."""
    return {"results": await svc.tracker.run_due()}


@app.post("/tasks/export")
async def export_task(request: Request) -> dict[str, Any]:
    """Cloud Scheduler -> Pub/Sub push target: copy new audit + episodic rows to BigQuery."""
    s = get_settings()
    if not s.analytics_dataset:
        return {"skipped": "VAKRITI_ANALYTICS_DATASET is not set"}
    return {"loaded": await BigQueryExporter(svc.repo, svc.memory, s.gcp_project, s.analytics_dataset).export()}


# ---------------------------------------------------------------- WhatsApp webhook
@app.get("/webhooks/whatsapp")
async def wa_verify(request: Request) -> PlainTextResponse:
    q = request.query_params
    if q.get("hub.verify_token") == get_settings().whatsapp_verify_token:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403)


@app.post("/webhooks/whatsapp")
async def wa_inbound(body: dict[str, Any]) -> dict[str, Any]:
    handled = 0
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                case = await _case_for_phone(m.get("from", ""))
                if case is None:
                    continue
                if m.get("type") == "image":
                    data, mime = await svc.whatsapp.download_media(m["image"]["id"])
                    asyncio.create_task(svc.supervisor.add_document(case.id, data, mime, None, "whatsapp"))
                elif m.get("type") == "text":
                    bus.publish(case.id, "whatsapp_in", {"body": m["text"]["body"]})
                handled += 1
    return {"handled": handled}


async def _case_for_phone(phone: str):
    tail = phone[-10:]
    for c in await svc.repo.list_cases(500):
        if str(c.facts.get("phone", ""))[-10:] == tail and c.status != "closed":
            return c
    return None


@app.post("/api/cases/{case_id}/whatsapp-sim")
async def whatsapp_sim(case_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """Simulated WhatsApp photo (when Meta credentials are not configured)."""
    data = await file.read()
    bus.publish(case_id, "whatsapp_in", {"body": f"[photo] {file.filename}"})
    return await svc.supervisor.add_document(case_id, data, file.content_type or "image/jpeg", None, "whatsapp")


# ---------------------------------------------------------------- websockets
@app.websocket("/ws/events/{topic}")
async def ws_events(ws: WebSocket, topic: str) -> None:
    await ws.accept()
    q = bus.subscribe(topic)
    try:
        if topic != "*":
            for r in hitl.pending(topic):
                await ws.send_json({"type": "hitl_open", "topic": topic, "data": r.public()})
        while True:
            await ws.send_json(await q.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.unsubscribe(topic, q)


@app.websocket("/ws/voice/{case_id}")
async def ws_voice(ws: WebSocket, case_id: str) -> None:
    await ws.accept()
    if not await svc.repo.get_case(case_id):
        await ws.close(code=4404)
        return
    session = LiveCaseSession(svc.supervisor, case_id, ws.send_bytes, ws.send_json)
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


@app.websocket("/ws/ivr")
async def ws_ivr(ws: WebSocket) -> None:
    """Twilio Media Streams compatible: {"event": "start"|"media"|"stop", ...}. Each call opens a new case."""
    await ws.accept()
    case = await svc.repo.create_case(csc_id="IVR")
    stream_sid: dict[str, str] = {}

    async def to_caller(pcm24k: bytes) -> None:
        if sid := stream_sid.get("sid"):
            await ws.send_json({"event": "media", "streamSid": sid, "media": {"payload": ivr.pcm24k_to_outbound(pcm24k)}})

    async def control(msg: dict[str, Any]) -> None:
        if msg.get("type") == "interrupted" and (sid := stream_sid.get("sid")):
            await ws.send_json({"event": "clear", "streamSid": sid})  # barge-in on the phone line

    session = LiveCaseSession(svc.supervisor, case.id, to_caller, control)
    svc.sessions[case.id] = session
    runner = asyncio.create_task(session.run())
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("event") == "start":
                stream_sid["sid"] = msg["start"]["streamSid"]
                await svc.repo.append(case.id, "ivr_call_started", "system", {"channel": "ivr"})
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
