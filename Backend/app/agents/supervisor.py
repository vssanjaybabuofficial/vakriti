"""Case Supervisor: owns the case state machine and implements every tool the voice concierge can call.

Gemini (Live) converses and chooses tools; this class enforces order, rules, HITL and the Guardian.
Every model-backed step runs through the CHARIOT harness (app/harness) with a context pack built from
the case and agent memory (app/memory); outcomes and human corrections are written back as episodes.
"""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import timedelta
from enum import StrEnum
from typing import Any

from app.agents import documents as doc_agent
from app.agents import eligibility as elig_agent
from app.agents import intake
from app.config import Settings
from app.docs.pdf import image_to_pdf
from app.docs.vault import Vault
from app.events import bus
from app.guardian.guardian import Guardian, PolicyViolation
from app.harness.chariot import check_authority, grounding_problems
from app.harness.context import build_context
from app.harness.loop import Level, Verdict, as_dict, run_step
from app.hitl import HitlKind, HitlManager
from app.rules.engine import Outcome, evaluate, suggest_schemes
from app.store.models import utcnow
from app.store.repo import Repo

log = logging.getLogger(__name__)
Notify = Callable[[str], Awaitable[None]]  # injects a system note into the live voice session

READBACK_FIELDS = ["beneficiary_name", "scheme", "hospital", "package", "claim_amount"]  # prototype default


def readback_fields(scheme: Any = None) -> list[str]:
    """Read-back fields come from the scheme YAML (`readback:`); the prototype list otherwise."""
    return list(scheme.readback) if scheme is not None and getattr(scheme, "readback", None) else READBACK_FIELDS


class CaseStatus(StrEnum):
    """Case lifecycle (contract section 3). The agent only ever saves drafts; a human submits and pays."""

    INTAKE = "intake"
    ELIGIBILITY = "eligibility"
    INELIGIBLE = "ineligible"
    DOCUMENTS = "documents"
    READBACK = "readback"
    ON_HOLD_REVIEW = "on_hold_review"
    DRAFT_SAVING = "draft_saving"
    DRAFT_SAVED = "draft_saved"
    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    QUERY_RAISED = "query_raised"
    APPROVED = "approved"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"


# Statuses used only by the prototype final-submit flow (VAKRITI_PORTAL_MODE=final_submit).
LEGACY_STATUSES = frozenset({"submitting", "awaiting_otp", "portal_failed", "closed"})

_S = CaseStatus
TRANSITIONS: dict[CaseStatus, frozenset[CaseStatus]] = {
    _S.INTAKE: frozenset({_S.ELIGIBILITY, _S.INELIGIBLE, _S.DOCUMENTS, _S.ON_HOLD_REVIEW}),
    _S.ELIGIBILITY: frozenset({_S.INTAKE, _S.INELIGIBLE, _S.DOCUMENTS, _S.ON_HOLD_REVIEW}),
    _S.INELIGIBLE: frozenset({_S.INTAKE, _S.ELIGIBILITY, _S.DOCUMENTS, _S.ON_HOLD_REVIEW}),
    _S.DOCUMENTS: frozenset({_S.INTAKE, _S.ELIGIBILITY, _S.INELIGIBLE, _S.READBACK, _S.ON_HOLD_REVIEW,
                             _S.DRAFT_SAVING}),
    _S.READBACK: frozenset({_S.INTAKE, _S.ELIGIBILITY, _S.INELIGIBLE, _S.DOCUMENTS, _S.ON_HOLD_REVIEW,
                            _S.DRAFT_SAVING}),
    # A hold is sticky: only ClaimChecks.clear_hold releases it (back to the status before the hold).
    _S.ON_HOLD_REVIEW: frozenset({_S.REJECTED}),
    _S.DRAFT_SAVING: frozenset({_S.DRAFT_SAVED, _S.FAILED, _S.READBACK, _S.DOCUMENTS}),
    _S.DRAFT_SAVED: frozenset({_S.DRAFT_SAVING, _S.SUBMITTED, _S.READBACK, _S.DOCUMENTS, _S.ON_HOLD_REVIEW}),
    _S.SUBMITTED: frozenset({_S.UNDER_REVIEW, _S.QUERY_RAISED, _S.APPROVED, _S.REJECTED, _S.COMPLETED}),
    _S.UNDER_REVIEW: frozenset({_S.QUERY_RAISED, _S.APPROVED, _S.REJECTED, _S.COMPLETED}),
    _S.QUERY_RAISED: frozenset({_S.UNDER_REVIEW, _S.APPROVED, _S.REJECTED}),
    _S.APPROVED: frozenset({_S.COMPLETED, _S.REJECTED}),
    _S.COMPLETED: frozenset(),
    _S.REJECTED: frozenset(),
    _S.FAILED: frozenset({_S.DRAFT_SAVING, _S.READBACK, _S.DOCUMENTS, _S.INTAKE}),
}
PORTAL_PROGRESS = [_S.SUBMITTED, _S.UNDER_REVIEW, _S.QUERY_RAISED, _S.APPROVED, _S.COMPLETED]


def can_transition(current: str | None, new: str) -> bool:
    """True when `current -> new` is allowed (same status is a no-op). Unknown/legacy statuses are permissive."""
    if current == new:
        return True
    try:
        return CaseStatus(new) in TRANSITIONS[CaseStatus(current or "intake")]
    except ValueError:
        return True


class Supervisor:
    def __init__(self, repo: Repo, guardian: Guardian, hitl: HitlManager, vault: Vault, settings: Settings,
                 portal: Any, tracker: Any = None, memory: Any = None):
        self.repo, self.guardian, self.hitl, self.vault, self.s = repo, guardian, hitl, vault, settings
        self.portal = portal
        self.tracker = tracker
        self.memory = memory
        self._misses: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._notifiers: dict[str, Notify] = {}
        self._bg: set[asyncio.Task[Any]] = set()
        guardian.register("submit_application", self._commit_submission)

    # ------------------------------------------------------------------ helpers
    def attach_notifier(self, case_id: str, fn: Notify) -> None:
        self._notifiers[case_id] = fn

    def detach_notifier(self, case_id: str) -> None:
        self._notifiers.pop(case_id, None)

    async def notify(self, case_id: str, message: str) -> None:
        bus.publish(case_id, "agent_note", {"message": message})
        if fn := self._notifiers.get(case_id):
            try:
                await fn(message)
            except Exception:
                log.exception("notifier failed")

    async def _context(self, agent: str, action: str, case: Any, query: str = ""):
        return await build_context(self.memory, agent, action, case, query, self.s.memory_episode_window)

    async def _remember_human(self, case_id: str, agent: str, action: str, summary: str) -> None:
        """A human had to step in: store it as an episode so the agent's next context carries the lesson."""
        if self.memory is not None:
            await self.memory.record_episode(agent, action, "human", summary, case_id=case_id)

    def _spawn(self, coro: Awaitable[Any]) -> None:
        t = asyncio.ensure_future(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    async def _card(self, case_id: str) -> dict[str, Any]:
        c = await self.repo.get_case(case_id)
        assert c is not None
        card = {"id": c.id, "status": c.status, "scheme": c.scheme, "language": c.language, "facts": c.facts,
                "documents": {k: {kk: vv for kk, vv in v.items() if kk != "uri"} for k, v in c.documents.items()},
                "decision": c.decision, "arn": c.arn, "portal_status": c.portal_status,
                "consent_at": c.consent_at.isoformat() if c.consent_at else None}
        bus.publish(case_id, "case_card", card)
        return card

    async def _set(self, case_id: str, **fields: Any) -> None:
        if "status" in fields and fields["status"] != "on_hold_review":
            current = await self.repo.get_case(case_id)
            if current is not None and current.status == "on_hold_review":
                fields.pop("status")  # a hold is sticky: only clearing it changes the status
        await self.repo.update_case(case_id, **fields)
        await self._card(case_id)

    # ------------------------------------------------------------------ tools
    async def record_consent(self, case_id: str, language: str = "ta") -> dict[str, Any]:
        await self._set(case_id, consent_at=utcnow(), language=language)
        await self.repo.append(case_id, "consent_recorded", "citizen", {"language": language, "purpose": "welfare claim filing"})
        return {"ok": True}

    async def extract_case_entities(self, case_id: str, transcript: str) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None
        state: dict[str, Any] = {}
        ctx = await self._context("agent:intake", "extract_case_entities", case, transcript[-400:])
        rendered = ctx.render(self.s.context_char_budget)

        async def act(attempt: int, feedback: list[str]) -> intake.IntakeResult:
            return await intake.extract(transcript, case.facts, feedback, context=rendered)

        def verify(res: intake.IntakeResult) -> Verdict:
            facts, conf, problems = intake.validate_facts(res)
            state.update(facts=facts, conf=conf, res=res)
            hard = [p for p in problems if "unknown field" not in p and "ration card" not in p]
            return Verdict(not hard, "; ".join(problems) or "schema valid")

        outcome = await run_step("extract_case_entities", case_id, act, verify, self.s.max_harness_retries,
                                 agent="agent:intake", context=ctx)
        if "res" not in state:  # every attempt raised (e.g. Gemini unreachable): nothing was heard reliably
            await self.repo.append(case_id, "extraction_failed", "agent:intake", {"harness": as_dict(outcome)})
            return {"facts": case.facts, "error": "extraction unavailable",
                    "ask_again": [], "operator_typing": [], "corrections": {},
                    "instruction": "Apologise briefly: the details could not be processed just now. Ask the "
                                   "operator to enter them on the console, and do not check eligibility yet."}
        facts: dict[str, Any] = state.get("facts", {})
        conf: dict[str, float] = state.get("conf", {})
        accepted = {k: v for k, v in facts.items() if conf.get(k, 0) >= self.s.low_confidence_threshold}
        unsure = [k for k in facts if k not in accepted]

        corrections = {k: {"from": case.facts[k], "to": v} for k, v in accepted.items()
                       if k in case.facts and case.facts[k] != v}
        new_facts = {**case.facts, **accepted}
        language = state["res"].language if "res" in state else case.language
        await self._set(case_id, facts=new_facts, language=language)
        await self.repo.append(case_id, "facts_extracted", "agent:intake",
                               {"accepted": accepted, "unsure": unsure, "harness": as_dict(outcome)})
        for k, c in corrections.items():
            bus.publish(case_id, "correction", {"field": k, **c})

        hand_off = []
        for k in unsure:
            self._misses[case_id][k] += 1
            if self._misses[case_id][k] >= self.s.max_asr_misses:
                hand_off.append(k)
                self._spawn(self._operator_field_entry(case_id, k, facts.get(k)))
        for k in accepted:
            self._misses[case_id].pop(k, None)

        return {
            "facts": new_facts,
            "ask_again": [k for k in unsure if k not in hand_off],
            "operator_typing": hand_off,
            "corrections": corrections,
            "instruction": ("Confirm corrected values aloud briefly. " if corrections else "")
            + (f"Ask the citizen to repeat: {', '.join(k for k in unsure if k not in hand_off)}. " if unsure else "")
            + (f"Tell the citizen the operator will type {', '.join(hand_off)}. " if hand_off else ""),
        }

    async def _operator_field_entry(self, case_id: str, field: str, heard: Any) -> None:
        req = self.hitl.open(case_id, HitlKind.FIELD_ENTRY, f"Please type the {field.replace('_', ' ')}",
                             field=field, heard=heard)
        res = await self.hitl.wait(req)
        value = res.get("value")
        if value in (None, ""):
            return
        case = await self.repo.get_case(case_id)
        assert case is not None
        if field in intake.NUMERIC:
            value = int(float(str(value).replace(",", "")))
        await self._set(case_id, facts={**case.facts, field: value})
        await self.repo.append(case_id, "field_typed", "operator", {"field": field, "value": value})
        await self._remember_human(case_id, "agent:intake", "extract_case_entities",
                                   f"{field} was misheard {self.s.max_asr_misses}x (heard {heard!r}); operator typed it. "
                                   f"Ask for {field.replace('_', ' ')} slowly, digit by digit.")
        self._misses[case_id].pop(field, None)
        await self.notify(case_id, f"The operator entered {field.replace('_', ' ')}. Continue the case.")

    async def update_case_facts(self, case_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None
        if case.client_id is not None:  # 2.0 case: validated facts, sources, stale decision reset, claim checks
            from app.core import core

            out = await core.cases.set_facts(case_id, updates, "assistant", None)
            return {"facts": out.get("facts", case.facts), "rejected": out.get("rejected", {})}
        clean = {k: v for k, v in updates.items() if k in intake.ALLOWED_FIELDS}
        for k in clean.keys() & intake.NUMERIC:
            clean[k] = int(float(str(clean[k]).replace(",", "")))
        for k, v in clean.items():
            if k in case.facts and case.facts[k] != v:
                bus.publish(case_id, "correction", {"field": k, "from": case.facts[k], "to": v})
        await self._set(case_id, facts={**case.facts, **clean})
        await self.repo.append(case_id, "facts_updated", "agent:concierge", clean)
        return {"facts": {**case.facts, **clean}}

    async def check_eligibility(self, case_id: str, scheme: str | None = None) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None
        facts = dict(case.facts)
        docs = set(case.documents)
        if scheme:
            decision = evaluate(scheme, facts, docs)
        else:
            ranked = suggest_schemes(facts)
            eligible = [d for d in ranked if d.outcome == Outcome.ELIGIBLE]
            if len(eligible) > 1:
                req = self.hitl.open(case_id, HitlKind.SCHEME_CHOICE, "More than one scheme fits. Pick one.",
                                     options=[d.scheme for d in eligible])
                choice = (await self.hitl.wait(req, timeout=120)).get("scheme", eligible[0].scheme)
                decision = next(d for d in eligible if d.scheme == choice)
            else:
                decision = ranked[0]
            decision = evaluate(decision.scheme, facts, docs)
        lang = case.language or "ta"

        async def explain(attempt: int, feedback: list[str]) -> str:
            return await elig_agent.explain(decision, lang, feedback)

        def grounded(text: str) -> Verdict:
            problems = elig_agent.honesty_check(decision, text, facts)
            return Verdict(not problems, "; ".join(problems) or "grounded in decision")

        async def template(_: list[str]) -> str:
            return elig_agent.template_explanation(decision)

        explained = await run_step("explain_decision", case_id, explain, grounded, 2,
                                   agent="agent:eligibility", fallback=template)
        explanation = explained.value or elig_agent.template_explanation(decision)
        await self._set(case_id, scheme=decision.scheme, decision=decision.to_dict(),
                        facts={**facts, "scheme": decision.scheme},
                        status="documents" if decision.outcome == Outcome.ELIGIBLE else "eligibility")
        await self.repo.append(case_id, "eligibility_decided", "agent:eligibility", decision.to_dict())
        bus.publish(case_id, "tool_call", {"name": "check_eligibility", "status": "done",
                                           "reason": f"{decision.scheme} {decision.outcome.value} · "
                                                     f"{', '.join(r.rule_id for r in decision.failed_rules) or 'rules ' + ', '.join(decision.cited_rules[:3])}"})
        out = {**decision.to_dict(), "explanation": explanation}
        if decision.outcome == Outcome.INELIGIBLE:
            out["instruction"] = ("Explain why, citing the rule, and offer the next route (another scheme, "
                                  "or the operator). Do not submit.")
        return out

    # ---------------------------------------------------------- documents
    async def add_document(self, case_id: str, image: bytes, mime: str, expected_type: str | None = None,
                           source: str = "counter") -> dict[str, Any]:
        """Called from console upload / camera / WhatsApp webhook (not by the voice model)."""
        holder: dict[str, doc_agent.DocInspection] = {}
        ctx = await self._context("agent:documents", "verify_documents", await self.repo.get_case(case_id),
                                  f"{expected_type or ''} document photo")
        rendered = ctx.render(self.s.context_char_budget)

        async def act(attempt: int, feedback: list[str]) -> doc_agent.DocInspection:
            holder["doc"] = await doc_agent.inspect(image, mime, expected_type, feedback, context=rendered)
            return holder["doc"]

        outcome = await run_step("verify_documents", case_id, act, doc_agent.verify_inspection,
                                 self.s.max_harness_retries, agent="agent:documents", context=ctx)
        doc = holder.get("doc")
        doc_type = (doc.doc_type if doc else expected_type) or "other"
        if doc is None:  # the check itself never ran (e.g. Gemini unreachable): the photo may be fine
            status = "check_unavailable"
        else:
            status = ("verified" if outcome.level == Level.COMMIT
                      else "needs_retake" if outcome.level == Level.L3_HUMAN else "unreadable")
        issues = list(dict.fromkeys(outcome.reasons))  # retries repeat the same error
        uri = None
        if status == "verified":
            pdf = image_to_pdf(image, self.s.pdf_max_bytes, title=f"{case_id}_{doc_type}")
            uri = self.vault.put(f"{case_id}/{doc_type}.pdf", pdf, "application/pdf")
        case = await self.repo.get_case(case_id)
        assert case is not None
        entry = {"status": status, "source": source, "holder_name": doc.holder_name if doc else "",
                 "other_names": doc.other_names if doc else [], "numbers": doc.numbers if doc else {},
                 "issues": issues, "uri": uri}
        await self._set(case_id, documents={**case.documents, doc_type: entry})
        await self.repo.append(case_id, "document_checked", "agent:documents",
                               {"doc_type": doc_type, "status": status, "harness": as_dict(outcome)})
        if status == "check_unavailable":
            await self.notify(case_id, f"The {doc_type.replace('_', ' ')} could not be checked right now. "
                                       "Keep the photo; the operator can upload it again shortly.")
        elif status != "verified":
            await self.notify(case_id, f"The {doc_type.replace('_', ' ')} photo is not usable "
                                       f"({'; '.join(issues)}). Ask for a clearer photo.")
        return {"doc_type": doc_type, **{k: v for k, v in entry.items() if k != "uri"}}

    async def verify_documents(self, case_id: str) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None
        required = (case.decision or {}).get("missing_documents") or []
        missing = [d for d in required if d not in case.documents]
        bad = {k: v["issues"] for k, v in case.documents.items() if v.get("status") != "verified"}
        beneficiary = case.facts.get("beneficiary_name", "")
        mismatches = doc_agent.cross_check_names(beneficiary, case.documents) if beneficiary else []
        result: dict[str, Any] = {"verified": [k for k, v in case.documents.items() if v.get("status") == "verified"],
                                  "missing": missing, "problems": bad, "name_mismatches": mismatches}
        if mismatches and not case.facts.get("affidavit_approved"):
            result["instruction"] = ("Names differ across documents. Tell the citizen a self-declaration "
                                     "affidavit is being prepared for the operator to approve.")
            self._spawn(self._affidavit_flow(case_id, beneficiary, mismatches, case.facts.get("applicant_name")))
        elif missing:
            result["instruction"] = f"Ask for these documents: {', '.join(missing)}."
        elif any(v.get("status") == "check_unavailable" for v in case.documents.values()):
            result["instruction"] = ("Document checking is unavailable right now. Do not ask for new photos; "
                                     "tell the citizen the operator will re-check them shortly.")
        elif bad:
            result["instruction"] = f"Ask for clearer photos of: {', '.join(bad)}."
        else:
            result["instruction"] = "All documents verified. Proceed to read_back."
        bus.publish(case_id, "tool_call", {"name": "verify_documents", "status": "human" if mismatches else "done",
                                           "reason": "name mismatch → operator" if mismatches
                                           else f"{len(result['verified'])} verified"})
        return result

    async def _affidavit_flow(self, case_id: str, beneficiary: str, mismatches: list[dict[str, Any]],
                              applicant: str | None) -> None:
        async def act(attempt: int, feedback: list[str]) -> str:
            return await doc_agent.draft_affidavit(beneficiary, mismatches, applicant)

        def grounded(text: str) -> Verdict:
            problems = grounding_problems(text or "", require=[beneficiary, "[SIGNATURE]"])
            return Verdict(not problems, "; ".join(problems) or "names and placeholders present")

        async def template(_: list[str]) -> str:
            variants = ", ".join(m["found"] for m in mismatches)
            return (f"I, {applicant or beneficiary}, declare that {beneficiary} and {variants} refer to one and the "
                    "same person.\n[SIGNATURE] [DATE] [PLACE]")

        drafted = await run_step("draft_affidavit", case_id, act, grounded, 2, agent="agent:documents",
                                 fallback=template)
        draft = drafted.value or await template([])
        bus.publish(case_id, "tool_call", {"name": "generate_affidavit", "status": "human", "reason": "awaiting operator"})
        req = self.hitl.open(case_id, HitlKind.AFFIDAVIT, "Approve self-declaration affidavit", draft=draft,
                             mismatches=mismatches)
        res = await self.hitl.wait(req)
        case = await self.repo.get_case(case_id)
        assert case is not None
        if res.get("approved"):
            text = res.get("text") or draft
            uri = self.vault.put(f"{case_id}/affidavit.txt", text.encode(), "text/plain")
            docs = {**case.documents, "affidavit": {"status": "verified", "source": "generated", "holder_name": beneficiary,
                                                    "other_names": [], "numbers": {}, "issues": [], "uri": uri}}
            await self._set(case_id, documents=docs, facts={**case.facts, "affidavit_approved": True})
            await self.repo.append(case_id, "affidavit_approved", "operator", {"mismatches": mismatches})
            bus.publish(case_id, "tool_call", {"name": "generate_affidavit", "status": "done", "reason": "approved by operator"})
            await self.notify(case_id, "The operator approved the affidavit. Continue to read_back.")
        else:
            await self.repo.append(case_id, "affidavit_rejected", "operator", {})
            await self.notify(case_id, "The operator rejected the affidavit. Ask the operator how to proceed.")

    # ---------------------------------------------------------- read-back & submit
    async def read_back(self, case_id: str) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None
        fields = {k: case.facts[k] for k in READBACK_FIELDS if k in case.facts}
        try:
            prop = await self.guardian.propose(case_id, "submit_application", fields, case.language or "ta")
        except PolicyViolation as pv:
            return {"blocked": True, "code": pv.code, "reason": str(pv),
                    "instruction": "Explain what is still needed. Do not claim the application is filed."}
        await self._set(case_id, status="readback")
        return {"proposal_id": prop.id, "readback": prop.readback,
                "instruction": "Read this text to the citizen word for word, then wait for yes/no or a correction."}

    async def confirm_read_back(self, case_id: str, proposal_id: str, confirmed: bool,
                                corrections: dict[str, Any] | None = None) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None
        try:
            prop = await self.guardian.fetch(proposal_id)
        except KeyError as exc:
            raise PolicyViolation("not_found", "no such proposal") from exc
        if prop.case_id != case_id:
            raise PolicyViolation("not_allowed", "that proposal belongs to another case")
        if corrections:
            clean = {k: v for k, v in corrections.items() if k in intake.ALLOWED_FIELDS or k == "scheme"}
            await self._remember_human(case_id, "agent:intake", "extract_case_entities",
                                       "citizen corrected at read-back: " + ", ".join(
                                           f"{k} {case.facts.get(k)!r} -> {v!r}" for k, v in clean.items()))
            for k in clean.keys() & intake.NUMERIC:
                clean[k] = int(float(str(clean[k]).replace(",", "")))
            await self.update_case_facts(case_id, clean)
            if "claim_amount" in clean or "package" in clean:
                await self.check_eligibility(case_id, case.scheme)  # re-run rules on changed amount
            prop = await self.guardian.confirm(proposal_id, False, clean, case.language or "ta")
            return {"proposal_id": prop.id, "readback": prop.readback,
                    "instruction": "Read back ONLY this changed value and ask again."}
        prop = await self.guardian.confirm(proposal_id, confirmed, language=case.language or "ta")
        if not confirmed:
            return {"state": prop.state.value, "instruction": "Ask what is wrong."}
        bus.publish(case_id, "tool_call", {"name": "read_back", "status": "done", "reason": "citizen said yes"})
        return {"state": prop.state.value, "undo_seconds": self.guardian.undo_seconds,
                "instruction": f"Tell the citizen filing starts in {int(self.guardian.undo_seconds)} seconds and the "
                               "operator can still undo. You will get a note when the portal needs the OTP or returns the ARN."}

    async def _commit_submission(self, case_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        grant = check_authority("agent:portal", "submit_application", via_guardian=True)  # only the Guardian calls this
        await self.repo.append(case_id, "authority_granted", "agent:guardian",
                               {"agent": "agent:portal", "action": "submit_application", "grant": grant})
        await self._set(case_id, status="submitting")
        self._spawn(self._run_portal(case_id))
        return {"queued": True}

    async def _run_portal(self, case_id: str) -> None:
        case = await self.repo.get_case(case_id)
        assert case is not None
        bus.publish(case_id, "tool_call", {"name": "submit_application", "status": "running", "reason": "filling portal"})

        async def otp_provider() -> str:
            await self._set(case_id, status="awaiting_otp")
            bus.publish(case_id, "tool_call", {"name": "submit_application", "status": "human", "reason": "waiting for OTP"})
            await self.notify(case_id, "The portal sent an Aadhaar OTP to the citizen's phone. Ask the citizen to read "
                                       "it to the operator, who will type it. Do not repeat the OTP aloud.")
            req = self.hitl.open(case_id, HitlKind.OTP, "Enter the OTP the citizen received")
            res = await self.hitl.wait(req, timeout=600)
            await self.repo.append(case_id, "otp_entered", "operator", {"otp": res.get("otp", "")})
            return str(res.get("otp", ""))

        try:
            result = await self.portal.submit(case, otp_provider, lambda e: bus.publish(case_id, "portal", e))
        except Exception as exc:
            log.exception("portal failed")
            await self._set(case_id, status="portal_failed")
            await self.repo.append(case_id, "portal_failed", "agent:portal", {"error": str(exc)})
            self.hitl.open(case_id, HitlKind.ESCALATION, "Portal submission failed after retries. File manually?",
                           error=str(exc))
            await self.notify(case_id, "The portal is not responding. The operator will finish this filing manually.")
            return
        arn = result["arn"]
        await self._set(case_id, status="submitted", arn=arn, submitted_at=utcnow(), portal_status="submitted",
                        next_check_at=utcnow() + timedelta(days=5))
        await self.repo.append(case_id, "application_submitted", "agent:portal", result)
        bus.publish(case_id, "tool_call", {"name": "submit_application", "status": "done", "reason": f"ARN {arn}"})
        if self.tracker:
            self._spawn(self.tracker.send_receipt(case_id))
        spoken = " ".join(arn.replace("-", " - "))
        await self.notify(case_id, f"Submitted. ARN is {arn}. Read it to the citizen slowly: {spoken}. "
                                   "Say a WhatsApp receipt is coming.")

    async def get_case_status(self, case_id: str) -> dict[str, Any]:
        return await self._card(case_id)
