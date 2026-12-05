"""Tracking agent: polls portal status every 5-7 days, chases queries on WhatsApp, drafts CPGRAMS
grievances on SLA breach (operator approves). Uses a simulated clock so the demo can 'skip ahead 7 days'."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app import gemini
from app.channels.whatsapp import WhatsApp
from app.config import Settings
from app.events import bus
from app.hitl import HitlKind, HitlManager
from app.store.repo import Repo

log = logging.getLogger(__name__)

SLA_DAYS = {"submitted": 7, "under_review": 15, "query_raised": 7}
GRIEVANCE_SYSTEM = """Draft a concise, polite CPGRAMS grievance (English, <150 words) about a delayed Tamil Nadu
CMCHIS claim. Include ARN, scheme, dates and current status. No Aadhaar numbers. Plain text."""


class SimClock:
    def __init__(self) -> None:
        self.offset = timedelta()

    def now(self) -> datetime:
        return datetime.now(UTC) + self.offset

    def advance(self, days: float) -> datetime:
        self.offset += timedelta(days=days)
        return self.now()


class Tracker:
    def __init__(self, repo: Repo, portal: Any, hitl: HitlManager, settings: Settings, whatsapp: WhatsApp | None = None):
        self.repo, self.portal, self.hitl, self.s = repo, portal, hitl, settings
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
        """Entry point for Cloud Scheduler -> Pub/Sub -> /tasks/track."""
        results = []
        for case in await self.repo.cases_due(self.clock.now()):
            results.append(await self.check(case.id))
        return results

    async def check(self, case_id: str) -> dict[str, Any]:
        case = await self.repo.get_case(case_id)
        assert case is not None and case.arn
        bus.publish(case_id, "tool_call", {"name": "track_status", "status": "running"})
        status = await self.portal.check_status(case.arn)
        prev = case.portal_status
        now = self.clock.now()
        await self.repo.update_case(case_id, portal_status=status["status"], next_check_at=now + timedelta(days=5))
        await self.repo.append(case_id, "status_checked", "agent:tracking", {"prev": prev, **status})
        bus.publish(case_id, "tool_call", {"name": "track_status", "status": "done", "reason": f"{prev} → {status['status']}"})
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
        submitted = case.submitted_at.replace(tzinfo=UTC) if case.submitted_at and case.submitted_at.tzinfo is None else case.submitted_at
        age = (now - submitted).days if submitted else 0
        sla = SLA_DAYS.get(status["status"])
        if sla and age > sla:
            actions.append("grievance_draft")
            await self._escalate(case_id, case, status, age)
        return {"case_id": case_id, "status": status["status"], "actions": actions}

    async def _escalate(self, case_id: str, case: Any, status: dict[str, Any], age: int) -> None:
        prompt = (f"ARN {case.arn}; scheme {case.scheme}; submitted {age} days ago; status '{status['text']}'; "
                  f"beneficiary {case.facts.get('beneficiary_name', '')}; district {case.facts.get('district', 'Chennai')}.")
        try:
            draft = await gemini.text(self.s.flash_model, prompt, system=GRIEVANCE_SYSTEM)
        except Exception:  # noqa: BLE001
            draft = f"Grievance: CMCHIS application {case.arn} pending for {age} days ({status['text']}). Kindly expedite."
        req = self.hitl.open(case_id, HitlKind.ESCALATION, "SLA breached: approve CPGRAMS grievance?", draft=draft,
                             age_days=age)
        await self.repo.append(case_id, "grievance_drafted", "agent:tracking", {"age_days": age, "hitl": req.id})
