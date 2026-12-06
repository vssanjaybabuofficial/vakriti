"""Bridges a browser/IVR audio stream to a Gemini Live session and the Case Supervisor.

Client -> server: binary PCM16 mono 16 kHz frames; JSON {"type": "vad", "speech": bool} | {"type": "text", ...}
Server -> client: binary PCM16 24 kHz frames; JSON {"type": "interrupted" | "transcript" | "latency" ...}
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from google.genai import types

from app.agents.supervisor import Supervisor
from app.config import get_settings
from app.events import bus
from app.gemini import live_client
from app.telemetry.latency import latency
from app.voice.prompts import SYSTEM_INSTRUCTION, V2_SYSTEM_INSTRUCTION
from app.voice.tools import TOOLS

log = logging.getLogger(__name__)
SendBytes = Callable[[bytes], Awaitable[None]]
SendJson = Callable[[dict[str, Any]], Awaitable[None]]


V2_ROLES = frozenset({"citizen", "csc_operator", "district_officer", "platform_admin"})


def live_config(resume_handle: str | None = None, system_instruction: str = SYSTEM_INSTRUCTION,
                tools: list[types.Tool] | None = None) -> types.LiveConnectConfig:
    s = get_settings()
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=system_instruction,
        tools=TOOLS if tools is None else tools,
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=s.voice_name))
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        # Crowded counter: low start sensitivity so background chatter doesn't trigger barge-in,
        # but a real interruption from the citizen still does.
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                prefix_padding_ms=200,
                silence_duration_ms=600,
            ),
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
        ),
        context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
        session_resumption=types.SessionResumptionConfig(handle=resume_handle),
    )


class LiveCaseSession:
    def __init__(self, supervisor: Supervisor, case_id: str, send_bytes: SendBytes, send_json: SendJson,
                 router: Any = None, user: Any = None):
        from app.assistant.tools import ToolRouter

        self.sup, self.case_id = supervisor, case_id
        self.router = router or ToolRouter(supervisor)
        self.user = user
        self.send_bytes, self.send_json = send_bytes, send_json
        self.audio_in: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=200)
        self.transcript: list[tuple[str, str]] = []
        self._partial = {"citizen": "", "vakriti": ""}
        self._speech_end: float | None = None
        self._awaiting_first_audio = False
        self._session: Any = None
        self._resume_handle: str | None = None
        self._closed = asyncio.Event()
        # Transcript lines are also stored as messages (modality "live") in the case conversation. Writes run as
        # tracked tasks so a session never leaves an un-awaited task behind (they are awaited on close).
        self._writes: set[asyncio.Task[Any]] = set()
        self._conversation_id: str | None = None

    # ------------------------------------------------------------------ client input
    async def push_audio(self, pcm16k: bytes) -> None:
        if self.audio_in.full():
            self.audio_in.get_nowait()
        await self.audio_in.put(pcm16k)

    def mark_vad(self, speech: bool) -> None:
        if not speech:
            self._speech_end = time.perf_counter()
            self._awaiting_first_audio = True

    async def send_text(self, text: str) -> None:
        if self._session:
            await self._session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=text)]), turn_complete=True)

    async def notify(self, message: str) -> None:
        await self.send_text(f"[SYSTEM NOTE] {message}")

    def close(self) -> None:
        self._closed.set()
        if self.audio_in.full():  # a full queue must not stop close() (QueueFull would skip the caller's cleanup)
            self.audio_in.get_nowait()
        self.audio_in.put_nowait(None)

    # ------------------------------------------------------------------ main loop
    async def run(self) -> None:
        self.sup.attach_notifier(self.case_id, self.notify)
        try:
            while not self._closed.is_set():
                try:
                    await self._run_once()
                except Exception as exc:  # noqa: BLE001
                    if self._closed.is_set():
                        break
                    log.warning("live session dropped (%s); reconnecting with resumption", exc)
                    bus.publish(self.case_id, "voice_status", {"state": "reconnecting"})
                    await asyncio.sleep(0.5)
        finally:
            self.sup.detach_notifier(self.case_id)
            await self.flush_writes()

    # ------------------------------------------------------------------ 2.0 vs prototype cases
    def _role(self) -> str:
        """The signed-in role's tools for a 2.0 case (legacy open-API users act as a CSC operator)."""
        role = getattr(self.user, "role", None)
        if self.user is None or getattr(self.user, "legacy", False) or role not in V2_ROLES:
            return "csc_operator"
        return str(role)

    async def _v2_case(self) -> Any:
        """The case when it is a 2.0 case (has a client), else None (prototype case: the concierge tools)."""
        case = await self.sup.repo.get_case(self.case_id)
        return case if case is not None and case.client_id is not None else None

    async def config(self) -> types.LiveConnectConfig:
        case = await self._v2_case()
        if case is None:
            return live_config(self._resume_handle)
        from app.core import core

        scheme = core.cases.scheme_of(case) if core.cases is not None else None
        decls = self.router.declarations(self._role(), scheme)
        return live_config(self._resume_handle, V2_SYSTEM_INSTRUCTION,
                           [types.Tool(function_declarations=decls)] if decls else [])

    async def _run_once(self) -> None:
        s = get_settings()
        config = await self.config()
        with latency.span("voice.connect"):
            cm = live_client().aio.live.connect(model=s.live_model, config=config)
            session = await cm.__aenter__()
        self._session = session
        bus.publish(self.case_id, "voice_status", {"state": "live", "model": s.live_model})
        up = asyncio.create_task(self._uplink(session))
        down = asyncio.create_task(self._downlink(session))
        closed = asyncio.create_task(self._closed.wait())
        try:
            done, _ = await asyncio.wait({up, down, closed}, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if t is not closed and t.exception():
                    raise t.exception()  # type: ignore[misc]
        finally:
            for t in (up, down, closed):
                t.cancel()
            self._session = None
            await cm.__aexit__(None, None, None)

    async def _uplink(self, session: Any) -> None:
        while True:
            chunk = await self.audio_in.get()
            if chunk is None:
                return
            await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000"))

    async def _downlink(self, session: Any) -> None:
        while True:
            async for msg in session.receive():
                await self._handle(session, msg)
                if msg.go_away is not None:
                    raise ConnectionResetError("server go_away")

    async def _handle(self, session: Any, msg: types.LiveServerMessage) -> None:
        if msg.session_resumption_update and msg.session_resumption_update.new_handle:
            self._resume_handle = msg.session_resumption_update.new_handle
        if msg.tool_call:  # tracked: an unreferenced task can be garbage-collected mid-call
            task = asyncio.create_task(self._run_tools(session, msg.tool_call))
            self._writes.add(task)
            task.add_done_callback(self._writes.discard)
        sc = msg.server_content
        if sc is None:
            return
        if sc.interrupted:
            await self.send_json({"type": "interrupted"})  # client flushes its playback buffer (barge-in)
            bus.publish(self.case_id, "barge_in", {})
            self._flush("vakriti")
        if sc.input_transcription and sc.input_transcription.text:
            self._partial["citizen"] += sc.input_transcription.text
            self._flush("vakriti")
        if sc.output_transcription and sc.output_transcription.text:
            self._partial["vakriti"] += sc.output_transcription.text
            self._flush("citizen")
        if sc.model_turn:
            for part in sc.model_turn.parts or []:
                if part.inline_data and part.inline_data.data:
                    if self._awaiting_first_audio and self._speech_end is not None:
                        ms = (time.perf_counter() - self._speech_end) * 1000
                        latency.record("voice.first_audio", ms)
                        self._awaiting_first_audio = False
                        await self.send_json({"type": "latency", "first_audio_ms": round(ms)})
                        bus.publish(self.case_id, "latency", {"first_audio_ms": round(ms)})
                    await self.send_bytes(part.inline_data.data)
        if sc.turn_complete:
            self._flush("citizen")
            self._flush("vakriti")

    def _flush(self, speaker: str) -> None:
        text = self._partial[speaker].strip()
        if not text:
            return
        self._partial[speaker] = ""
        self.transcript.append((speaker, text))
        bus.publish(self.case_id, "transcript", {"speaker": speaker, "text": text})
        try:
            task = asyncio.get_running_loop().create_task(self._persist(speaker, text))
        except RuntimeError:  # no running loop (sync unit tests)
            return
        self._writes.add(task)
        task.add_done_callback(self._writes.discard)

    async def record_line(self, speaker: str, text: str) -> None:
        """Text fallback / eval replay: one transcript line, stored like a spoken one."""
        self.transcript.append((speaker, text))
        bus.publish(self.case_id, "transcript", {"speaker": speaker, "text": text})
        await self._persist(speaker, text)

    async def flush_writes(self, timeout: float = 5.0) -> None:
        if self._writes:
            await asyncio.wait(set(self._writes), timeout=timeout)

    async def _persist(self, speaker: str, text: str) -> None:
        """Store a transcript line in the case's latest conversation (created on first use)."""
        from app.core import core

        if core.conversations is None or core.repo is None:
            return
        try:
            if self._conversation_id is None:
                convs = await core.conversations.for_case(self.case_id)
                if convs:
                    self._conversation_id = max(convs, key=lambda c: c.updated_at or c.created_at).id
                else:
                    case = await core.repo.get_case(self.case_id)
                    if case is None:
                        return
                    user_id = None if self.user is None or getattr(self.user, "legacy", False) else self.user.id
                    conv = await core.conversations.create(user_id, case.client_id, self.case_id)
                    self._conversation_id = conv.id
            role = "user" if speaker == "citizen" else "assistant"
            user_id = self.user.id if role == "user" and self.user is not None and \
                not getattr(self.user, "legacy", False) else None
            await core.conversations.add(self._conversation_id, role, text, modality="live", user_id=user_id)
        except Exception:  # a transcript write must never break the live call
            log.exception("could not store a live transcript line for case %s", self.case_id)

    def transcript_text(self) -> str:
        lines = [f"{'Citizen' if s == 'citizen' else 'Vakriti'}: {t}" for s, t in self.transcript]
        for s in ("citizen", "vakriti"):
            if self._partial[s].strip():
                lines.append(f"{'Citizen' if s == 'citizen' else 'Vakriti'}: {self._partial[s].strip()}")
        return "\n".join(lines[-60:])

    # ------------------------------------------------------------------ tools
    async def _run_tools(self, session: Any, tool_call: types.LiveServerToolCall) -> None:
        responses = await asyncio.gather(*(self._dispatch(fc) for fc in tool_call.function_calls or []))
        await session.send_tool_response(function_responses=list(responses))

    async def _dispatch(self, fc: types.FunctionCall) -> types.FunctionResponse:
        args = dict(fc.args or {})
        name = fc.name or ""
        bus.publish(self.case_id, "tool_call", {"name": name, "status": "running", "args": args})
        try:
            with latency.span(f"voice_tool.{name}", case=self.case_id):
                result = await self.call_tool(name, args)
        except Exception as exc:
            log.exception("tool %s failed", name)
            result = {"error": str(exc), "instruction": "Apologise briefly and ask the operator to help."}
        return types.FunctionResponse(id=fc.id, name=name, response={"result": json.loads(json.dumps(result, default=str))})

    async def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Every live-voice tool call goes through the ToolRouter. A 2.0 case gets the signed-in role's tools
        (authority: role:<role>; facts validated, drafts only); a prototype case the concierge tools."""
        from app.assistant.tools import ToolContext

        case = await self._v2_case()
        if case is not None:
            lang = case.language if case.language in {"en", "ta", "hi"} else "en"
            ctx = ToolContext(case_id=self.case_id, user=self.user, role=self._role(), channel="voice",
                              language=lang, client_id=case.client_id)
            result = await self.router.call(ctx, name, args)
            for card in ctx.cards:  # approval / hold cards show on the screen beside the call
                bus.publish(self.case_id, "card", card)
            return result
        if name == "extract_case_entities":
            self._flush("citizen")
        ctx = ToolContext(case_id=self.case_id, user=self.user, role="concierge", channel="voice",
                          transcript=self.transcript_text)
        return await self.router.call(ctx, name, args)
