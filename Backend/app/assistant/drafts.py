"""save_portal_draft: the only write the 2.0 agent can make on the portal, and only through the Guardian.

Policy (blocks the draft):  case not on hold - portal_draft consent - an active, unpaused portal link -
                            eligibility checked and not ineligible (unless an officer override) - claim checks
                            not holding the case.
Left for the citizen (shown, never blocking): missing or unclear documents, the fee, review and submit.
Commit: queue a `portal_draft` job; the FormPortalAgent saves the draft (upsert, so repeating is safe).
VAKRITI_PORTAL_MODE=final_submit switches the assistant back to the prototype's submit_application flow."""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select

from app.agents.supervisor import CaseStatus
from app.assistant.i18n import t
from app.consents import has_consent
from app.events import bus
from app.guardian.guardian import PolicyViolation
from app.harness.chariot import check_authority
from app.hitl import HitlKind
from app.store.entities import PortalDraft
from app.store.models import utcnow

log = logging.getLogger(__name__)
ACTION = "save_portal_draft"
# After the citizen submits on the portal, the portal is the source of truth: the agent never edits again.
SUBMITTED_STATUSES = frozenset({"submitted", "under_review", "query_raised", "approved", "completed", "rejected"})
OnSaved = Callable[[str, dict[str, Any]], Awaitable[None]]


class DraftService:
    def __init__(self, repo: Any, guardian: Any, cases: Any, worker: Any, links: Any, settings: Any,
                 checks: Any = None, notifier: Any = None, hitl: Any = None, supervisor: Any = None,
                 agent_factory: Callable[[Any], Any] | None = None) -> None:
        self.repo, self.guardian, self.cases, self.worker, self.links = repo, guardian, cases, worker, links
        self.s, self.checks, self.notifier, self.hitl, self.supervisor = settings, checks, notifier, hitl, supervisor
        self.agent_factory = agent_factory
        self.on_saved: list[OnSaved] = []
        guardian.register(ACTION, self._commit, policy=self.policy, undo_seconds=settings.draft_undo_seconds)
        worker.register("portal_draft", self.run_job)

    # ------------------------------------------------------------------ policy
    async def _ensure_not_submitted(self, case: Any) -> None:
        if case.status in SUBMITTED_STATUSES:
            raise PolicyViolation("already_submitted", "this application was already submitted on the portal")
        draft = await self.draft_for(case.id)
        if draft is not None and (draft.status or "draft") != "draft":
            raise PolicyViolation("already_submitted", "this application was already submitted on the portal")

    async def policy(self, case: Any, changes: dict[str, Any]) -> list[str]:
        if case.status == CaseStatus.ON_HOLD_REVIEW.value:
            raise PolicyViolation("on_hold", "the case is on hold for a manual check")
        await self._ensure_not_submitted(case)
        if not await has_consent(self.repo, case.client_id, "portal_draft"):
            raise PolicyViolation("no_consent", "portal_draft consent has not been given")
        link = await self.links.active_for(case.client_id) if self.links else None
        if link is None:
            raise PolicyViolation("no_portal_link", "the client's portal account is not linked")
        if self.links.is_paused(link):
            raise PolicyViolation("portal_link_paused", "portal access is paused after a new-device login")
        decision = case.decision or {}
        if not decision:
            raise PolicyViolation("not_checked", "eligibility has not been checked on the current facts")
        if decision.get("outcome") == "ineligible" and not (case.facts or {}).get("override_approved"):
            raise PolicyViolation("not_eligible", "the eligibility rules have not passed")
        if self.checks is not None:
            risk = await self.checks.run(case.id, trigger="draft")
            if risk.hold:
                raise PolicyViolation("on_hold", "the case is on hold for a manual check")
        return await self.left_for_citizen(case)

    async def left_for_citizen(self, case: Any) -> list[str]:
        scheme = self.cases.scheme_of(case)
        lang = case.language if case.language in {"en", "ta", "hi"} else "en"
        st = await self.cases.document_status(case)
        left = [t("left_upload", lang, doc=scheme.label(d, lang)) for d in st["missing"]]
        left += [t("left_retake", lang, doc=scheme.label(d, lang)) for d in st["problems"]]
        if scheme and scheme.fee:
            left.append(t("left_pay", lang, fee=scheme.fee))
        left.append(t("left_review", lang))
        return left

    # ------------------------------------------------------------------ propose
    def portal_fields(self, scheme: Any, facts: dict[str, Any], lang: str) -> list[dict[str, Any]]:
        out = []
        for step in scheme.portal.get("steps", []):
            for f in step.get("fields", []):
                value = facts.get(f["fact"])
                if value in (None, "") and f.get("optional"):
                    continue
                out.append({"key": f["fact"], "label": scheme.label(f["fact"], lang), "value": value})
        return out

    async def propose(self, case_id: str, user: Any, language: str = "en") -> dict[str, Any]:
        """Approval card data, or PolicyViolation (code: on_hold, no_consent, no_portal_link, ...)."""
        if self.s.portal_mode == "final_submit" and self.supervisor is not None:
            legacy = await self.supervisor.read_back(case_id)  # prototype: agent submits after read-back
            if legacy.get("blocked"):
                raise PolicyViolation(legacy["code"], legacy["reason"])
            return {"proposal_id": legacy["proposal_id"], "readback": legacy["readback"], "fields": [],
                    "left_for_citizen": [], "mode": "final_submit"}
        case = await self.repo.get_case(case_id)
        if case is None:
            raise PolicyViolation("no_case", "case not found")
        scheme = self.cases.scheme_of(case)
        if scheme is None or not scheme.portal:
            raise PolicyViolation("no_scheme", "choose a service first")
        lang = language if language in {"en", "ta", "hi"} else "en"
        missing = self.cases.missing_fields(scheme, case.facts or {})
        if missing:
            raise PolicyViolation("missing_facts", "missing details: " + ", ".join(missing))
        fields = self.portal_fields(scheme, case.facts or {}, lang)
        changes = {f["key"]: f["value"] for f in fields}
        readback = {k: (case.facts or {}).get(k) for k in scheme.readback if (case.facts or {}).get(k) is not None}
        labels = {f["key"]: (f.get("label") or {}) for f in scheme.fields}
        # A citizen's own case is always confirmed by the citizen, whoever prepared the card.
        audience = "citizen" if user.role == "citizen" or case.owner_user_id else "operator"
        prop = await self.guardian.propose(case_id, ACTION, changes, lang, readback_fields=readback,
                                           audience=audience, created_by=user.id, labels=labels)
        await self.cases.set_status(case_id, CaseStatus.READBACK.value)
        return {"proposal_id": prop.id, "scheme": scheme.code, "readback": prop.readback, "fields": fields,
                "left_for_citizen": prop.left_for_citizen}

    # ------------------------------------------------------------------ commit + job
    async def _commit(self, case_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        grant = check_authority("agent:portal", ACTION, via_guardian=True)  # only the Guardian calls this
        await self.repo.append(case_id, "authority_granted", "agent:guardian",
                               {"agent": "agent:portal", "action": ACTION, "grant": grant})
        await self.cases.set_status(case_id, CaseStatus.DRAFT_SAVING.value)
        # The job saves exactly what was confirmed (the read-back), not whatever the facts are when it runs.
        job = await self.worker.enqueue("portal_draft", {"case_id": case_id, "facts": dict(changes)},
                                        dedupe_key=f"draft:{case_id}")
        bus.publish(case_id, "tool_call", {"name": ACTION, "status": "running", "reason": "saving portal draft"})
        return {"queued": True, "job_id": job.id}

    async def run_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        case_id = payload["case_id"]
        case = await self.repo.get_case(case_id)
        if case is None:
            return {"skipped": "no case"}
        # Re-check at run time: a hold or a portal submission may have happened since the confirmation.
        held = case.status == CaseStatus.ON_HOLD_REVIEW.value
        if not held and self.checks is not None:
            held = (await self.checks.run(case_id, trigger="draft")).hold
        if held:
            case = await self.repo.get_case(case_id)
            if case.hold_prev_status in {CaseStatus.DRAFT_SAVING.value, CaseStatus.READBACK.value}:
                await self.repo.update_case(case_id, hold_prev_status=CaseStatus.DOCUMENTS.value)  # re-confirm later
            await self.repo.append(case_id, "draft_skipped", "agent:portal", {"reason": "on_hold"})
            bus.publish(case_id, "tool_call", {"name": ACTION, "status": "human", "reason": "on hold"})
            return {"skipped": "on_hold"}
        try:
            await self._ensure_not_submitted(case)
        except PolicyViolation:
            await self.repo.append(case_id, "draft_skipped", "agent:portal", {"reason": "already_submitted"})
            return {"skipped": "already_submitted"}
        confirmed = payload.get("facts")
        facts = dict(case.facts or {})
        if confirmed is not None:
            changed = sorted(k for k, v in confirmed.items() if facts.get(k) != v)
            if changed:  # a detail changed after the read-back: never save what the citizen did not confirm
                await self.repo.append(case_id, "draft_skipped", "agent:portal",
                                       {"reason": "facts_changed", "fields": changed})
                await self.cases.set_status(case_id, CaseStatus.DOCUMENTS.value)
                bus.publish(case_id, "tool_call", {"name": ACTION, "status": "failed",
                                                   "reason": "details changed after the confirmation"})
                return {"skipped": "facts_changed", "fields": changed}
            facts.update(confirmed)
        scheme = self.cases.scheme_of(case)
        link = await self.links.active_for(case.client_id)
        left = await self.left_for_citizen(case)
        try:
            if link is None:
                raise RuntimeError("portal link missing")
            existing = await self.draft_for(case_id)
            docs = [d for d in await self.cases.documents.for_case(case) if d.status == "verified"]
            agent = self._agent(scheme)
            result = await agent.save_draft(facts, docs, await self.links.access_token(link),
                                            self.links.client, existing.draft_ref if existing else None,
                                            on_event=lambda e: bus.publish(case_id, "portal", e))
        except Exception as exc:
            log.exception("draft save failed for %s", case_id)
            await self.cases.set_status(case_id, CaseStatus.FAILED.value, force=True)
            await self.repo.append(case_id, "draft_failed", "agent:portal", {"error": str(exc)[:300]})
            bus.publish(case_id, "tool_call", {"name": ACTION, "status": "failed", "reason": str(exc)[:120]})
            if self.hitl is not None:
                self.hitl.open(case_id, HitlKind.ESCALATION, "Saving the portal draft failed. Fill it by hand?",
                               audience="operator", detached=True, error=str(exc)[:300])
            raise
        draft = await self._upsert_draft(case, link.id, scheme.portal.get("service_code", scheme.code), result, left)
        await self.cases.set_status(case_id, CaseStatus.DRAFT_SAVED.value, force=True)
        await self.repo.append(case_id, "draft_saved", "agent:portal",
                               {"draft_ref": draft.draft_ref, "metrics": result.get("metrics", {})})
        card = {"type": "draft_saved", "data": {"draft_ref": draft.draft_ref, "portal_url": draft.portal_url,
                                                "left_for_citizen": left}}
        bus.publish(case_id, "card", card)
        bus.publish(case_id, "tool_call", {"name": ACTION, "status": "done", "reason": draft.draft_ref})
        for cb in self.on_saved:
            try:
                await cb(case_id, card)
            except Exception:
                log.exception("on_saved callback failed")
        if self.notifier is not None:
            lang = case.language if case.language in {"en", "ta", "hi"} else "en"
            await self.notifier.notify_case(case, "draft_saved", "Draft saved",
                                            t("draft_saved", lang, ref=draft.draft_ref),
                                            data={"draft_ref": draft.draft_ref, "portal_url": draft.portal_url})
        return {"draft_ref": draft.draft_ref, "portal_url": draft.portal_url}

    def _agent(self, scheme: Any) -> Any:
        if self.agent_factory is not None:
            return self.agent_factory(scheme)
        from app.agents.form_portal import FormPortalAgent

        return FormPortalAgent(scheme, self.s.portal_base_url, self.cases.documents.vault,
                               memory=getattr(self.cases, "memory", None), headless=self.s.portal_agent_headless,
                               use_vision_heal=self.s.portal_agent_vision_heal and not self.s.fake_llm)

    async def draft_for(self, case_id: str) -> PortalDraft | None:
        async with self.repo.sessions() as s:
            return (await s.execute(select(PortalDraft).where(PortalDraft.case_id == case_id)
                                    .order_by(PortalDraft.created_at.desc()))).scalar()

    async def _upsert_draft(self, case: Any, link_id: str, code: str, result: dict[str, Any],
                            left: list[str]) -> PortalDraft:
        async with self.repo.sessions() as s:
            row = (await s.execute(select(PortalDraft).where(PortalDraft.draft_ref == result["draft_ref"]))).scalar()
            if row is None:
                row = PortalDraft(case_id=case.id, link_id=link_id, service_code=code, draft_ref=result["draft_ref"])
                s.add(row)
            row.portal_url = result.get("portal_url")
            row.state, row.status, row.left_for_citizen, row.synced_at = "draft", "draft", left, utcnow()
            await s.commit()
            return row
