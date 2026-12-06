"""ToolRouter: the one place every assistant / voice tool call goes through.

- `ToolContext` carries who is acting (user, role), on which case/client/conversation, over which channel and in
  which language. Tools only ever see the signed-in user's own case: there is no tool that lists or reads other
  users, so even a tricked model cannot leak data.
- Authority: each role's tools are listed in the CHARIOT manifest (`role:<role>`, `agent:concierge` for the
  prototype live voice); anything else is denied before it runs.
- Writes go through the Guardian (`propose_draft` -> approval card -> `confirm_proposal`).
- Tools return data plus an `instruction_code`; cards for the UI are collected on `ctx.cards`.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from google.genai import types

from app.assistant.i18n import t
from app.guardian.guardian import PolicyViolation
from app.harness.chariot import AuthorityDenied, check_authority
from app.rules.registry import public_view

log = logging.getLogger(__name__)

LEGACY_TOOLS = ("record_consent", "extract_case_entities", "update_case_facts", "check_eligibility",
                "verify_documents", "read_back", "confirm_read_back", "get_case_status")
BLOCK_CARDS = {"no_portal_link": "link_portal", "portal_link_paused": "info", "on_hold": "hold",
               "no_consent": "info", "not_eligible": "info", "missing_facts": "info", "not_checked": "info"}


@dataclass
class ToolContext:
    case_id: str | None = None
    user: Any = None
    role: str = "citizen"  # citizen | csc_operator | district_officer | platform_admin | concierge (live voice)
    channel: str = "app"  # app | csc | voice | whatsapp | ivr
    language: str = "en"
    client_id: str | None = None
    conversation_id: str | None = None
    message_id: str | None = None
    transcript: Callable[[], str] | None = None
    cards: list[dict[str, Any]] = field(default_factory=list)
    case_changed: Callable[[str], Any] | None = None  # called when start_application creates a case

    @property
    def agent(self) -> str:
        return "agent:concierge" if self.role == "concierge" else f"role:{self.role}"

    @property
    def user_id(self) -> str | None:
        return getattr(self.user, "id", None)


S = types.Schema
TT = types.Type


def _decl(name: str, description: str, props: dict[str, types.Schema] | None = None,
          required: list[str] | None = None) -> types.FunctionDeclaration:
    return types.FunctionDeclaration(name=name, description=description,
                                     parameters=S(type=TT.OBJECT, properties=props or {}, required=required or []))


def _facts_schema(scheme: Any | None) -> types.Schema:
    """`set_facts.facts` generated from the scheme's fields (M4: no hard-coded field lists)."""
    if scheme is None or not scheme.fields:
        return S(type=TT.OBJECT, description="field -> value", properties={"note": S(type=TT.STRING)})
    props = {}
    for f in scheme.fields:
        if f.get("hidden"):
            continue
        typ = TT.NUMBER if f.get("type") == "number" else TT.STRING
        props[f["key"]] = S(type=typ, description=(f.get("label") or {}).get("en", f["key"]))
    return S(type=TT.OBJECT, properties=props)


class ToolRouter:
    def __init__(self, supervisor: Any = None, cases: Any = None, drafts: Any = None, checks: Any = None,
                 registry: Any = None, guardian: Any = None) -> None:
        self.sup, self.cases, self.drafts, self.checks = supervisor, cases, drafts, checks
        self.registry, self.guardian = registry, guardian

    # ------------------------------------------------------------------ declarations
    def declarations(self, role: str, scheme: Any = None) -> list[types.FunctionDeclaration]:
        codes = ", ".join(self.registry.public_codes) if self.registry else "DHAS, DEP, DIC"
        all_decls = {
            "list_schemes": _decl("list_schemes", "List the services this assistant can help with."),
            "scheme_info": _decl("scheme_info", "Rules, documents and fee of one service. Answer questions ONLY "
                                 "from this data.", {"scheme": S(type=TT.STRING, description=codes)}, ["scheme"]),
            "start_application": _decl("start_application", "Start (or switch) the application for a service.",
                                       {"scheme": S(type=TT.STRING, description=codes)}, ["scheme"]),
            "set_facts": _decl("set_facts", "Record details the user stated explicitly. Never guess values.",
                               {"facts": _facts_schema(scheme)}, ["facts"]),
            "check_eligibility": _decl("check_eligibility", "Run the fixed eligibility rules. The rules decide, "
                                       "never you. Returns outcome and rule ids to cite."),
            "documents_needed": _decl("documents_needed", "Which documents are still needed or unclear."),
            "propose_draft": _decl("propose_draft", "Prepare the approval card for saving a DRAFT on the portal. "
                                   "Only when eligible and all details are known."),
            "confirm_proposal": _decl("confirm_proposal", "Record the user's explicit yes/no to the approval card.",
                                      {"proposal_id": S(type=TT.STRING), "confirmed": S(type=TT.BOOLEAN)},
                                      ["proposal_id", "confirmed"]),
            "get_case_status": _decl("get_case_status", "The current case: status, facts, decision, draft."),
            "flag_fraud_intent": _decl("flag_fraud_intent", "Call when the user asks for help faking facts, "
                                       "documents or identity. Then refuse politely.",
                                       {"reason": S(type=TT.STRING)}, ["reason"]),
        }
        return [d for name, d in all_decls.items() if self.allowed(role, name)]

    def allowed(self, role: str, name: str) -> bool:
        agent = "agent:concierge" if role == "concierge" else f"role:{role}"
        try:
            check_authority(agent, name, via_guardian=True)
            return True
        except AuthorityDenied:
            return False

    # ------------------------------------------------------------------ dispatch
    async def call(self, ctx: ToolContext, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            check_authority(ctx.agent, name, via_guardian=True)
        except AuthorityDenied as denied:
            return {"error": "not_allowed", "message": str(denied)}
        if ctx.role == "concierge":
            try:
                return await self._legacy(ctx, name, args)
            except PolicyViolation as pv:
                return {"error": pv.code, "message": str(pv)}
        handler = getattr(self, f"_t_{name}", None)
        if handler is None:
            return {"error": f"unknown tool {name}"}
        try:
            return await handler(ctx, args or {})
        except PolicyViolation as pv:
            return self._blocked(ctx, pv)

    def _blocked(self, ctx: ToolContext, pv: PolicyViolation) -> dict[str, Any]:
        kind = BLOCK_CARDS.get(pv.code, "info")
        lang = ctx.language
        if kind == "link_portal":
            card = {"type": "link_portal", "data": {}}
            text = t("link_portal", lang)
        elif kind == "hold":
            text = t("hold", lang)
            card = {"type": "hold", "data": {"reason": text}}
        elif pv.code == "no_consent":
            staff = ctx.role in {"csc_operator", "district_officer", "platform_admin"}
            text = t("need_consent_operator" if staff else "need_consent", lang)
            # still an "info" card (contract), plus an action the apps turn into a button to the consent section
            card = {"type": "info", "data": {"text": text, "action": "consent", "purpose": "portal_draft"}}
        else:
            text = t("blocked", lang, why=str(pv))
            card = {"type": "info", "data": {"text": text}}
        ctx.cards.append(card)
        return {"blocked": True, "code": pv.code, "reason": str(pv), "say": text, "instruction_code": "blocked"}

    async def _legacy(self, ctx: ToolContext, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """The prototype live-voice tools (moved here from LiveCaseSession.call_tool)."""
        sup, cid = self.sup, ctx.case_id
        match name:
            case "record_consent":
                return await sup.record_consent(cid, args.get("language", "ta"))
            case "extract_case_entities":
                return await sup.extract_case_entities(cid, ctx.transcript() if ctx.transcript else "")
            case "update_case_facts":
                return await sup.update_case_facts(cid, args)
            case "check_eligibility":
                return await sup.check_eligibility(cid, args.get("scheme"))
            case "verify_documents":
                return await sup.verify_documents(cid)
            case "read_back":
                return await sup.read_back(cid)
            case "confirm_read_back":
                return await sup.confirm_read_back(cid, args["proposal_id"], bool(args.get("confirmed")),
                                                   args.get("corrections") or None)
            case "get_case_status":
                return await sup.get_case_status(cid)
        return {"error": f"unknown tool {name}"}

    # ------------------------------------------------------------------ 2.0 tools
    async def _case(self, ctx: ToolContext) -> Any:
        if not ctx.case_id:
            raise PolicyViolation("no_case", "start an application first")
        case = await self.cases.repo.get_case(ctx.case_id)
        if case is None:
            raise PolicyViolation("no_case", "case not found")
        return case

    async def _t_list_schemes(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        return {"schemes": [{"code": s.code, "name": s.name(ctx.language), "kind": s.kind, "fee": s.fee}
                            for s in self.registry.public()]}

    async def _t_scheme_info(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        code = str(args.get("scheme", "")).upper()
        if not self.registry.is_public(code):
            return {"error": "unknown_scheme", "available": self.registry.public_codes}
        s = self.registry.active(code)
        return {**public_view(s), "rules": [{"id": r["id"], "text": r["text"]} for r in s.rules],
                "source": f"{s.code} {s.version}"}

    async def _t_start_application(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        code = str(args.get("scheme", "")).upper()
        if not self.registry.is_public(code):
            return {"error": "unknown_scheme", "available": self.registry.public_codes}
        if ctx.case_id:
            case = await self.cases.repo.get_case(ctx.case_id)
            if case is not None and case.scheme != code:
                if case.status not in {"intake", "eligibility", "ineligible", "documents"}:
                    return {"error": "case_in_progress", "message": "finish or cancel the current application first"}
                case = await self.cases.set_scheme(case.id, code)
        else:
            client = await self.cases.client(ctx.client_id)
            if client is None:
                return {"error": "no_client"}
            case = await self.cases.create(ctx.user, client, code, ctx.channel)
            ctx.case_id = case.id
            if ctx.case_changed is not None:
                await ctx.case_changed(case.id)
        scheme = self.cases.scheme_of(case)
        missing = self.cases.missing_fields(scheme, case.facts or {})
        return {"case_id": case.id, "scheme": code, "name": scheme.name(ctx.language), "missing": missing,
                "next_question": self._ask(scheme, missing, ctx.language), "instruction_code": "ask_next"}

    @staticmethod
    def _ask(scheme: Any, missing: list[str], lang: str) -> str | None:
        if not missing:
            return None
        f = scheme.get_field(missing[0]) or {}
        return (f.get("ask") or {}).get(lang) or (f.get("ask") or {}).get("en") or scheme.label(missing[0], lang)

    async def _t_set_facts(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        case = await self._case(ctx)
        facts = args.get("facts") or {}
        if not isinstance(facts, dict) or not facts:
            return {"error": "no facts given"}
        out = await self.cases.set_facts(case.id, facts, "assistant", ctx.user_id, ctx.message_id)
        if ctx.role == "citizen":
            out.pop("risk", None)  # risk reasons are staff-only (citizens see "needs a manual check")
        case = await self.cases.repo.get_case(case.id)
        scheme = self.cases.scheme_of(case)
        if case.status == "on_hold_review":
            ctx.cards.append({"type": "hold", "data": {"reason": t("hold", ctx.language)}})
            return {**out, "on_hold": True, "instruction_code": "on_hold", "say": t("hold", ctx.language)}
        return {**out, "next_question": self._ask(scheme, out.get("missing", []), ctx.language),
                "instruction_code": "ask_next" if out.get("missing") else "check_eligibility"}

    async def _t_check_eligibility(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        case = await self._case(ctx)
        out = await self.cases.check_eligibility(case.id)
        if "card" in out:
            ctx.cards.append(out.pop("card"))
        out["instruction_code"] = {"eligible": "explain_eligible", "ineligible": "explain_ineligible"}.get(
            out.get("outcome"), "ask_next")
        return out

    async def _t_documents_needed(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        case = await self._case(ctx)
        scheme = self.cases.scheme_of(case)
        st = await self.cases.document_status(case)
        need = st["missing"] + [d for d in st["problems"] if d not in st["missing"]]
        docs = [{"type": d, "label": scheme.label(d, ctx.language)} for d in need]
        if docs:
            ctx.cards.append({"type": "documents_needed", "data": {"documents": docs}})
        return {"missing": st["missing"], "problems": st["problems"], "verified": st["verified"],
                "optional": st["optional"], "instruction_code": "ask_documents" if docs else "propose_draft"}

    async def _t_propose_draft(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        case = await self._case(ctx)
        data = await self.drafts.propose(case.id, ctx.user, ctx.language)
        ctx.cards.append({"type": "approval", "data": data})
        return {**data, "instruction_code": "await_approval"}

    async def _t_confirm_proposal(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        case = await self._case(ctx)
        prop = await self.guardian.fetch(str(args.get("proposal_id", "")))
        if prop.case_id != case.id:
            return {"error": "not_allowed", "message": "that proposal belongs to another case"}
        prop = await self.guardian.confirm(prop.id, bool(args.get("confirmed")), language=ctx.language,
                                           actor="citizen" if ctx.role == "citizen" else "operator")
        return {"state": prop.state.value, "undo_seconds": self.guardian.undo_seconds_for(prop.action),
                "instruction_code": "saving" if prop.state.value == "undo_window" else "rejected"}

    async def _t_get_case_status(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        case = await self._case(ctx)
        card = await self.cases.card(case)
        keys = ("id", "scheme", "status", "facts", "decision", "portal_draft") + (() if ctx.role == "citizen"
                                                                                   else ("risk",))
        return {k: card[k] for k in keys}

    async def _t_flag_fraud_intent(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        district = getattr(ctx.user, "district_id", None)
        flag_id = await self.checks.fraud_intent(ctx.user_id, ctx.case_id, ctx.client_id,
                                                 str(args.get("excerpt", "")), str(args.get("reason", "")), district)
        return {"flag_id": flag_id, "instruction_code": "refuse"}
