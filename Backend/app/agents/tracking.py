"""Tracking agent: polls portal status every 5-7 days, chases queries on WhatsApp, drafts demo
grievances on SLA breach (operator approves). Uses a simulated clock so the demo can 'skip ahead 7 days'.

The due-case sweep is a bounded harness loop (run_loop); each portal status check and grievance draft is a
harnessed step with retries, honesty checks (the draft must carry this case's ARN and nothing invented)
and a template fallback."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app import gemini
from app.channels.whatsapp import WhatsApp
from app.config import Settings
from app.events import bus
from app.harness.chariot import grounding_problems
from app.harness.loop import Level, Verdict, run_loop, run_step
from app.hitl import HitlKind, HitlManager
from app.store.repo import Repo

log = logging.getLogger(__name__)

SLA_DAYS = {"submitted": 7, "under_review": 15, "query_raised": 7}
GRIEVANCE_SYSTEM = """Draft a concise, polite grievance for the demo grievance inbox (English, <150 words) about a
delayed Demo State welfare application. Include ARN, scheme, dates and current status. No Aadhaar numbers. Plain
text."""


class SimClock:
    def __init__(self) -> None:
        self.offset = timedelta()

    def now(self) -> datetime:
        return datetime.now(UTC) + self.offset

    def advance(self, days: float) -> datetime:
        self.offset += timedelta(days=days)
        return self.now()


class Tracker:
    def __init__(self, repo: Repo, portal: Any, hitl: HitlManager, settings: Settings, whatsapp: WhatsApp | None = None,
                 memory: Any = None):
        self.repo, self.portal, self.hitl, self.s = repo, portal, hitl, settings
        self.memory = memory
        self.wa = whatsapp or WhatsApp()
        self.clock = SimClock()

    async def send_receipt(self, case_id: str) -> None:
        case = await self.repo.get_case(case_id)
        if case is None:
            return
        body = (f"Vakriti receipt: your {case.scheme} application for {case.facts.get('beneficiary_name', '')} "
                f"was filed. ARN {case.arn}. We will track it and message you on any update.")
        await self.wa.send_text(case_id, case.facts.get("phone"), body)
        await self.repo.append(case_id, "receipt_sent", "agent:tracking", {"channel": "whatsapp"})

    async def skip_ahead(self, days: float) -> list[dict[str, Any]]:
        self.clock.advance(days)
        try:
            async with httpx.AsyncClient(timeout=5) as http:
                await http.post(f"{self.s.portal_base_url}/dev/clock/advance", params={"days": days})
        except httpx.HTTPError:
            log.warning("portal clock not advanced")
        return await self.run_due()

    async def run_due(self) -> list[dict[str, Any]]:
        """Entry point for Cloud Scheduler -> Pub/Sub -> /tasks/track. A bounded loop: one due case per
        iteration, stops when none are left, on the iteration budget, or if a pass makes no progress."""
        handled: set[str] = set()

        async def observe() -> list[str]:
            return [c.id for c in await self.repo.cases_due(self.clock.now()) if c.id not in handled]

        async def step(remaining: list[str], _: int) -> dict[str, Any]:
            handled.add(remaining[0])
            return await self.check(remaining[0])

        loop = await run_loop("track_due_cases", "tracking", agent="agent:tracking", observe=observe,
                              done=lambda remaining: not remaining, step=step, max_iterations=200,
                              deadline_s=540, fingerprint=tuple, stop_on_escalation=False)
        if loop.stopped not in {"done"}:
            log.warning("tracking sweep stopped early: %s after %d case(s)", loop.stopped, loop.iterations)
        return loop.results

    async def check(self, case_id: str) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None and case.arn
        arn = case.arn

        async def act(attempt: int, feedback: list[str]) -> dict[str, Any]:
            return await self.portal.check_status(arn)

        def known(st: dict[str, Any]) -> Verdict:
            return Verdict(st.get("status") not in (None, "", "unknown"), f"portal status {st.get('status')!r}")

        checked = await run_step("track_status", case_id, act, known, self.s.max_harness_retries, agent="agent:tracking")
        now = self.clock.now()
        if checked.level != Level.COMMIT or checked.value is None:
            # Recovery: don't guess a status; try again tomorrow and leave a trace of why.
            await self.repo.update_case(case_id, next_check_at=now + timedelta(days=1))
            await self.repo.append(case_id, "status_check_failed", "agent:tracking", {"reasons": checked.reasons})
            return {"case_id": case_id, "status": "unknown", "actions": ["retry_tomorrow"]}
        status = checked.value
        prev = case.portal_status
        await self.repo.update_case(case_id, portal_status=status["status"], next_check_at=now + timedelta(days=5))
        await self.repo.append(case_id, "status_checked", "agent:tracking", {"prev": prev, **status})
        bus.publish(case_id, "tool_call", {"name": "track_status", "status": "done", "reason": f"{prev} → {status['status']}"})
        if self.memory is not None and status["status"] != prev:
            await self.memory.record_episode("agent:tracking", "track_status", "commit",
                                             f"portal moved {prev} -> {status['status']} after {self._age(case, now)} days",
                                             case_id=case_id)
        actions: list[str] = []
        if status["status"] != prev:
            if status["status"] == "query_raised":
                await self.wa.send_text(case_id, case.facts.get("phone"),
                                        f"Update on ARN {case.arn}: the department asks: {status['text']}. "
                                        "Please send a photo of the document here or visit the CSC.")
                actions.append("whatsapp_query")
            elif status["status"] in {"approved", "paid"}:
                await self.wa.send_text(case_id, case.facts.get("phone"), f"Good news! ARN {case.arn}: {status['text']}.")
                actions.append("whatsapp_update")
                if status["status"] == "paid":
                    await self.repo.update_case(case_id, status="closed", next_check_at=None)
        age = self._age(case, now)
        sla = SLA_DAYS.get(status["status"])
        if sla and age > sla:
            actions.append("grievance_draft")
            await self._escalate(case_id, case, status, age)
        return {"case_id": case_id, "status": status["status"], "actions": actions}

    @staticmethod
    def _age(case: Any, now: datetime) -> int:
        submitted = case.submitted_at
        if submitted is not None and submitted.tzinfo is None:
            submitted = submitted.replace(tzinfo=UTC)
        return (now - submitted).days if submitted else 0

    async def _escalate(self, case_id: str, case: Any, status: dict[str, Any], age: int) -> None:
        prompt = (f"ARN {case.arn}; scheme {case.scheme}; submitted {age} days ago; status '{status['text']}'; "
                  f"beneficiary {case.facts.get('beneficiary_name', '')}; district {case.facts.get('district', 'North District')}.")

        async def act(attempt: int, feedback: list[str]) -> str:
            extra = ("\nYour previous draft was rejected: " + "; ".join(feedback)) if feedback else ""
            return await gemini.text(self.s.flash_model, prompt + extra, system=GRIEVANCE_SYSTEM)

        def grounded(text: str) -> Verdict:
            problems = grounding_problems(text or "", facts=case.facts, arn=case.arn, require=[case.arn])
            return Verdict(not problems, "; ".join(problems) or "carries ARN, nothing invented")

        async def template(_: list[str]) -> str:
            return f"Grievance: {case.scheme} application {case.arn} pending for {age} days ({status['text']}). Kindly expedite."

        drafted = await run_step("draft_grievance", case_id, act, grounded, 2, agent="agent:tracking", fallback=template)
        draft = drafted.value or await template([])
        req = self.hitl.open(case_id, HitlKind.ESCALATION, "SLA breached: approve the grievance?", draft=draft,
                             age_days=age)
        await self.repo.append(case_id, "grievance_drafted", "agent:tracking", {"age_days": age, "hitl": req.id})
