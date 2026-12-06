"""Turn-based assistant (M6): Gemini Flash with function calling (at most 6 tool hops per turn), every call
through the ToolRouter. Falls back to the deterministic FallbackAssistant when VAKRITI_FAKE_LLM=true or Gemini is
unavailable.

Events (contract section 5, SSE): user_message, delta {text}, tool {name, status, summary}, card {type, data},
done {message}, error {code, message}. `turn()` yields (event, data) pairs; the API turns them into SSE."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from app.abuse.intent import REFUSAL, detect_fraud_intent
from app.assistant.conversations import public_message
from app.assistant.fallback import FallbackAssistant
from app.assistant.i18n import detect_language
from app.assistant.prompts import system_prompt
from app.assistant.tools import ToolContext, ToolRouter
from app.security.masking import mask_payload

log = logging.getLogger(__name__)
Emit = Callable[[str, dict[str, Any]], Awaitable[None]]

SUMMARIES = {"set_facts": lambda r: f"{len(r.get('accepted', {}))} detail(s) recorded",
             "check_eligibility": lambda r: f"{r.get('scheme', '')} {r.get('outcome', '')}".strip(),
             "start_application": lambda r: f"{r.get('scheme', '')} application",
             "documents_needed": lambda r: f"{len(r.get('missing', []))} document(s) missing",
             "propose_draft": lambda r: "approval card ready",
             "confirm_proposal": lambda r: r.get("state", ""),
             "flag_fraud_intent": lambda r: "request refused"}


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


class Assistant:
    def __init__(self, router: ToolRouter, cases: Any, conversations: Any, registry: Any, settings: Any) -> None:
        self.router, self.cases, self.conversations, self.registry, self.s = (router, cases, conversations,
                                                                              registry, settings)
        self.fallback = FallbackAssistant(cases, conversations, registry)

    def llm_available(self) -> bool:
        if self.s.fake_llm:
            return False
        if self.s.use_vertex:
            return bool(self.s.gcp_project)
        from app.security.secrets import secrets

        try:
            return bool(secrets().get("gemini_api_key"))
        except Exception:  # noqa: BLE001
            return False

    async def turn(self, ctx: ToolContext, conv: Any, user_msg: Any) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        q: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

        async def emit(event: str, data: dict[str, Any]) -> None:
            await q.put((event, data))

        async def run() -> None:
            try:
                await self._run(ctx, conv, user_msg, emit)
            except Exception as exc:
                log.exception("assistant turn failed")
                await emit("error", {"code": "assistant_failed", "message": str(exc)[:200]})
            finally:
                await q.put(None)

        task = asyncio.create_task(run())
        try:
            while (item := await q.get()) is not None:
                yield item
        finally:
            if not task.done():
                task.cancel()

    async def _run(self, ctx: ToolContext, conv: Any, user_msg: Any, emit: Emit) -> None:
        text = user_msg.text or ""
        ctx.language = detect_language(text, ctx.language)
        parts: list[str] = []
        tool_log: list[dict[str, Any]] = []

        async def say(sentence: str) -> None:
            parts.append(sentence)
            await emit("delta", {"text": sentence + " "})

        async def tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
            await emit("tool", {"name": name, "status": "running", "summary": ""})
            before = len(ctx.cards)
            result = await self.router.call(ctx, name, args)
            status = "failed" if result.get("error") else "human" if result.get("blocked") else "done"
            summary = result.get("reason") if result.get("blocked") else SUMMARIES.get(name, lambda r: "")(result)
            await emit("tool", {"name": name, "status": status, "summary": summary or ""})
            for card in ctx.cards[before:]:
                await emit("card", card)
            tool_log.append({"name": name, "status": status, "args": mask_payload(dict(args))})
            return result

        reason = detect_fraud_intent(text)
        if reason:
            await tool("flag_fraud_intent", {"reason": reason, "excerpt": text})
            await say(REFUSAL.get(ctx.language, REFUSAL["en"]))
        elif self.llm_available():
            try:
                await self._gemini(ctx, conv, text, emit, parts, tool)
            except Exception as exc:  # noqa: BLE001 - degrade to the offline assistant, never a dead chat
                log.warning("gemini assistant unavailable (%s); using the offline assistant", exc)
                if not parts:
                    conv = await self.conversations.get(conv.id)
                    await self.fallback.turn(ctx, conv, text, say, tool)
        else:
            await self.fallback.turn(ctx, conv, text, say, tool)

        reply = " ".join(p.strip() for p in parts if p.strip())
        msg = await self.conversations.add(conv.id, "assistant", reply, cards=list(ctx.cards),
                                           tool_data=tool_log, reply_to=user_msg.id)
        await emit("done", {"message": public_message(msg)})

    # ------------------------------------------------------------------ model path
    async def _gemini(self, ctx: ToolContext, conv: Any, text: str, emit: Emit, parts: list[str],
                      tool: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]) -> None:
        from google.genai import types

        from app import gemini

        case = await self.cases.repo.get_case(ctx.case_id) if ctx.case_id else None
        scheme = self.cases.scheme_of(case) if case is not None else None
        summary = ""
        if case is not None:
            summary = json.dumps(mask_payload({"status": case.status, "scheme": case.scheme,
                                               "facts": case.facts or {},
                                               "decision": (case.decision or {}).get("outcome")}),
                                 ensure_ascii=False, default=str)
        system = system_prompt(ctx.role, ctx.language, self.registry.public(), summary)
        contents: list[types.Content] = []
        for m in await self.conversations.recent(conv.id, self.s.assistant_history_messages):
            if m.role in {"user", "assistant"} and m.text:
                contents.append(types.Content(role="user" if m.role == "user" else "model",
                                              parts=[types.Part(text=m.text)]))
        if not contents or contents[-1].role != "user":
            contents.append(types.Content(role="user", parts=[types.Part(text=text)]))
        config = types.GenerateContentConfig(
            system_instruction=system, temperature=0.3,
            tools=[types.Tool(function_declarations=self.router.declarations(ctx.role, scheme))],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        for _hop in range(self.s.assistant_max_tool_hops):
            calls: list[types.FunctionCall] = []
            chunks: list[str] = []
            # Gemini 3 attaches thought signatures to the parts it returns; they must be sent back unchanged on the
            # next hop ("Function call is missing a thought_signature"), so keep the original parts, not rebuilt ones.
            raw_parts: list[types.Part] = []
            stream = await gemini.client().aio.models.generate_content_stream(
                model=self.s.flash_model, contents=contents, config=config)
            async for chunk in stream:
                for cand in chunk.candidates or []:
                    for part in (cand.content.parts if cand.content else None) or []:
                        if part.function_call is not None or part.text or getattr(part, "thought_signature", None):
                            raw_parts.append(part)
                        if part.function_call is not None:
                            calls.append(part.function_call)
                        elif part.text:
                            chunks.append(part.text)
                            parts.append(part.text)
                            await emit("delta", {"text": part.text})
            model_parts = raw_parts
            if model_parts:
                contents.append(types.Content(role="model", parts=model_parts))
            if not calls:
                return
            responses = []
            for fc in calls:
                args = dict(fc.args or {})
                if fc.name == "flag_fraud_intent":
                    args.setdefault("excerpt", text)
                result = await tool(fc.name or "", args)
                responses.append(types.Part.from_function_response(name=fc.name or "",
                                                                    response={"result": _jsonable(result)}))
            contents.append(types.Content(role="user", parts=responses))
        log.info("assistant stopped after %d tool hops", self.s.assistant_max_tool_hops)


async def transcribe(audio: bytes, mime: str, settings: Any) -> dict[str, Any]:
    """Voice note -> {text, language} with Gemini Flash (audio input)."""
    from google.genai import types
    from pydantic import BaseModel

    from app import gemini

    class Transcript(BaseModel):
        text: str
        language: str

    res = await gemini.structured(
        settings.flash_model,
        [types.Part.from_bytes(data=audio, mime_type=mime),
         "Transcribe this voice note exactly. It may be Tamil, English, Hindi or a mix. language = ta | en | hi."],
        Transcript, system="You transcribe citizens' voice notes for a government-services assistant. "
                           "Return only what was said. Never add content.")
    return {"text": res.text.strip(), "language": res.language if res.language in {"en", "ta", "hi"} else "en"}
