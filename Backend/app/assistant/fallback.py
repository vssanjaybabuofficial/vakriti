"""Offline, deterministic assistant (VAKRITI_FAKE_LLM=true, or whenever Gemini is unavailable).

Same tools, same Guardian, same cards as the model path; only the language understanding is keyword/regex.
Enough to demo and test the whole product without credentials:
service -> details one at a time -> rules -> documents -> approval card -> (approve) -> draft."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.assistant import extract as ex
from app.assistant.i18n import t
from app.guardian.readback import indian_amount

Say = Callable[[str], Awaitable[None]]
Tool = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
EARLY = {"intake", "eligibility", "ineligible", "documents"}
QUIET_FIELDS = {"state"}


def _fmt(scheme: Any, key: str, value: Any, lang: str) -> str:
    f = scheme.get_field(key) or {}
    shown = indian_amount(value) if f.get("type") == "number" else str(value)
    return f"{scheme.label(key, lang)} {shown}"


class FallbackAssistant:
    def __init__(self, cases: Any, conversations: Any, registry: Any) -> None:
        self.cases, self.conversations, self.registry = cases, conversations, registry

    async def turn(self, ctx: Any, conv: Any, text: str, say: Say, tool: Tool) -> None:
        state = dict(conv.state or {})
        lang = ctx.language
        schemes = self.registry.public()
        names = ", ".join(s.name(lang) for s in schemes)
        repo = self.cases.repo
        case = await repo.get_case(ctx.case_id) if ctx.case_id else None

        async def save() -> None:
            await self.conversations.update(conv.id, state=state)

        async def ask(scheme: Any, key: str, prefix: str = "") -> None:
            f = scheme.get_field(key) or {}
            question = (f.get("ask") or {}).get(lang) or (f.get("ask") or {}).get("en") or scheme.label(key, lang)
            state["pending"] = key
            await save()
            await say(f"{prefix} {question}".strip())

        # ------------------------------------------------------------ approval answer
        if case is not None and state.get("proposal_id") and case.status == "readback":
            if ex.is_yes(text):
                res = await tool("confirm_proposal", {"proposal_id": state["proposal_id"], "confirmed": True})
                if res.get("state") == "undo_window":
                    state.update(stage="saving", proposal_id=None)
                    await save()
                    await say(t("saving", lang))
                    return
            elif ex.is_no(text) and not ex.extract(text, self.cases.scheme_of(case)):
                await tool("confirm_proposal", {"proposal_id": state["proposal_id"], "confirmed": False})
                state.update(stage="documents", proposal_id=None)
                await save()
                await say(t("rejected", lang))
                return

        if case is not None and case.status in {"draft_saving", "draft_saved", "submitted", "under_review",
                                                "query_raised", "approved", "completed", "rejected"}:
            card = await tool("get_case_status", {})
            draft = card.get("portal_draft") or {}
            await say(t("draft_saved", lang, ref=draft.get("draft_ref", "…")) if draft
                      else t("saving", lang))
            return

        # ------------------------------------------------------------ questions about a service
        if ex.asks_documents(text):
            code = ex.detect_scheme(text, schemes) or (case.scheme if case is not None else None)
            if code:
                info = await tool("scheme_info", {"scheme": code})
                docs = ", ".join(d["label"].get(lang, d["label"]["en"]) for d in info.get("documents", [])
                                 if d.get("required"))
                await say(t("scheme_docs", lang, scheme=info["display_name"].get(lang, code), docs=docs,
                            fee=info.get("fee", 0)))
                if case is None:
                    return

        # ------------------------------------------------------------ which service
        if case is None or case.scheme is None:
            code = ex.detect_scheme(text, schemes)
            if code is None:
                if ex.is_greeting(text):
                    await say(t("greeting", lang, services=names))
                elif not ex.government_topic(text, schemes):
                    await say(t("off_topic", lang, services=names))
                else:
                    await say(t("which_service", lang, services=names))
                return
            res = await tool("start_application", {"scheme": code})
            if res.get("error"):
                await say(t("which_service", lang, services=names))
                return
            case = await repo.get_case(res["case_id"])
            state.update(pending=None, stage="intake", proposal_id=None)
            await say(t("started", lang, scheme=res["name"]))
        scheme = self.cases.scheme_of(case)

        # ------------------------------------------------------------ facts
        found = ex.extract(text, scheme, pending=state.get("pending"))
        if found:
            res = await tool("set_facts", {"facts": found})
            if res.get("on_hold"):
                await save()
                await say(t("hold", lang))
                return
            shown = [_fmt(scheme, k, v, lang) for k, v in res.get("accepted", {}).items() if k not in QUIET_FIELDS]
            if shown:
                await say(t("noted", lang, items="; ".join(shown)))
            pending = state.get("pending")
            if pending and pending in res.get("rejected", {}):
                f = scheme.get_field(pending) or {}
                question = (f.get("ask") or {}).get(lang) or scheme.label(pending, lang)
                await save()
                await say(t("not_understood", lang, field=scheme.label(pending, lang), ask=question))
                return
            case = await repo.get_case(case.id)
        if case.status == "on_hold_review":
            await say(t("hold", lang))
            return

        missing = self.cases.missing_fields(scheme, case.facts or {})
        rule_missing = [m for m in missing if m in scheme.rule_fields]
        if rule_missing:
            await ask(scheme, rule_missing[0])
            return

        # ------------------------------------------------------------ eligibility (rules decide)
        decision = case.decision
        if not decision:
            decision = await tool("check_eligibility", {})
            if decision.get("outcome") == "eligible":
                await say(t("eligible", lang, scheme=scheme.name(lang), rules=", ".join(decision["cited_rules"])))
        if decision.get("outcome") == "ineligible":
            why = "; ".join(f"{r['id']}: {r['text']}" for r in decision.get("failed_rules", []))
            state["pending"] = None
            await save()
            await say(t("ineligible", lang, scheme=scheme.name(lang), why=why))
            await say(t("ineligible_next", lang))
            return
        if decision.get("outcome") == "needs_info" and decision.get("missing_facts"):
            await ask(scheme, decision["missing_facts"][0])
            return
        if missing:
            await ask(scheme, missing[0])
            return
        state["pending"] = None

        # ------------------------------------------------------------ documents
        st = await self.cases.document_status(case)
        need = st["missing"] + [d for d in st["problems"] if d not in st["missing"]]
        stage = state.get("stage", "intake")
        if need and stage not in {"documents", "approval"}:
            await tool("documents_needed", {})
            state["stage"] = "documents"
            await save()
            await say(t("docs_needed", lang, docs=", ".join(scheme.label(d, lang) for d in need)))
            return
        if need and stage == "documents" and not (ex.is_done(text) or ex.is_later(text)):
            await save()
            await say(t("docs_still", lang, docs=", ".join(scheme.label(d, lang) for d in need)))
            return

        # ------------------------------------------------------------ approval card (Guardian)
        res = await tool("propose_draft", {})
        if res.get("blocked"):
            state["stage"] = "documents"
            await save()
            await say(res.get("say") or t("blocked", lang, why=res.get("reason", "")))
            return
        state.update(stage="approval", proposal_id=res.get("proposal_id"))
        await save()
        await say(t("approval", lang))
