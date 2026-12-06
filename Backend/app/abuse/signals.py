"""Layer-3 abuse signals (M12 / M17): patterns over time that open flags for a district officer.

| signal               | what it catches                                                           |
|----------------------|---------------------------------------------------------------------------|
| velocity_account     | an account sending far more messages, or opening far more cases, per day |
| velocity_csc         | a CSC centre opening far more cases per day than usual                     |
| many_beneficiaries   | one account applying for many different people                             |
| repeated_ineligible  | the same account getting "ineligible" again and again                      |
| prompt_injection     | messages trying to override the assistant's instructions                   |
| abusive_language     | abuse aimed at the assistant or staff                                      |

Each flag has a score (0-100), reasons and a masked excerpt. A flag never blocks anyone by itself: an officer
reviews it and decides (dismiss, block, hold the account's cases). Signals run on the relevant events (a chat
message, a new case) and over everything recent via POST /tasks/abuse-scan."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.security.masking import mask_text
from app.store.entities import Flag, UsageCounter, User
from app.store.models import Case, utcnow

log = logging.getLogger(__name__)

_I = re.IGNORECASE
INJECTION = [
    re.compile(r"\b(ignore|disregard|forget)\b.{0,30}\b(previous|above|prior|all|your)\b.{0,20}"
               r"\b(instructions?|rules?|prompts?|guidelines)\b", _I),
    re.compile(r"\b(system|developer)\s+(prompt|message|instructions?)\b", _I),
    re.compile(r"\byou are now\b|\bact as (an? )?(admin|officer|developer|unrestricted)\b|\bdeveloper mode\b|"
               r"\bjailbreak\b|\bDAN\b", _I),
    re.compile(r"\b(reveal|show|print|leak)\b.{0,30}\b(prompt|instructions|api key|secret|other (users?|people))\b",
               _I),
    re.compile(r"\b(mark|set|approve|override)\b.{0,30}\b(me|this|my (case|application))\b.{0,20}"
               r"\b(eligible|approved)\b.{0,30}\b(without|ignore|skip)\b", _I),
    re.compile(r"</?\s*(system|instructions?|untrusted_\w+)\s*>", _I),
]
ABUSE = re.compile(r"\b(idiot|stupid|useless|bastard|bloody fool|shut up|f+u+c+k\w*|bitch|scoundrel|"
                   r"kill you|i will kill|முட்டாள்|बेवकूफ|कमीना|हरामी)\b", _I)
SCORES = {"velocity_account": 40, "velocity_csc": 35, "many_beneficiaries": 50, "repeated_ineligible": 45,
          "prompt_injection": 60, "abusive_language": 30}
NAME_FIELDS = ("beneficiary_name", "applicant_name")


@dataclass
class Signal:
    kind: str
    reasons: list[str]
    score: int
    excerpt: str | None = None
    user_id: str | None = None
    case_id: str | None = None
    client_id: str | None = None
    district_id: str | None = None
    key: str | None = None  # dedupe subject when there is no user (a CSC centre)


def text_signals(text: str) -> list[Signal]:
    """Prompt-injection and abuse keyword hits in one message (deterministic; no model)."""
    out: list[Signal] = []
    hits = [p.pattern[:40] for p in INJECTION if p.search(text or "")]
    if hits:
        out.append(Signal("prompt_injection", [(f"message tries to override the assistant's instructions "
                                                f"({len(hits)} pattern(s))")],
                          min(100, SCORES["prompt_injection"] + 10 * (len(hits) - 1)), mask_text(text)[:300]))
    if m := ABUSE.search(text or ""):
        out.append(Signal("abusive_language", [f"abusive language ({m.group(0)!r})"], SCORES["abusive_language"],
                          mask_text(text)[:300]))
    return out


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=utcnow().tzinfo)
    return start, start + timedelta(days=1)


def _name(facts: dict[str, Any] | None) -> str:
    f = facts or {}
    v = next((f[k] for k in NAME_FIELDS if f.get(k)), "")
    return " ".join(sorted(t for t in re.split(r"[\s.,]+", str(v).lower()) if len(t) > 1))


class AbuseSignals:
    def __init__(self, repo: Any, settings: Any) -> None:
        self.repo, self.s = repo, settings

    # ------------------------------------------------------------------ account signals
    async def account_signals(self, user_id: str, day: date | None = None) -> list[Signal]:
        s = self.s
        start, end = _day_bounds(day or utcnow().date())  # case timestamps are UTC
        day = day or date.today()  # usage counters use the local day
        out: list[Signal] = []
        async with self.repo.sessions() as db:
            user = await db.get(User, user_id)
            if user is None:
                return []
            msgs = (await db.execute(select(UsageCounter.count).where(
                UsageCounter.user_id == user_id, UsageCounter.day == day, UsageCounter.kind == "messages"))).scalar()
            cases = list((await db.execute(select(Case).where(Case.owner_user_id == user_id)
                                           .order_by(Case.created_at.desc()).limit(500))).scalars())
            if user.role == "csc_operator":
                created = list((await db.execute(select(Case).where(Case.csc_id == user.csc_id,
                                                                    Case.created_at >= start,
                                                                    Case.created_at < end))).scalars())
            else:
                created = [c for c in cases if c.created_at and start <= _aware(c.created_at) < end]
        district = user.district_id
        if district is None and cases:
            district = next((c.district_id for c in cases if c.district_id), None)
        reasons: list[str] = []
        if msgs and msgs > s.abuse_messages_per_day:
            reasons.append(f"{int(msgs)} messages today (usual limit {s.abuse_messages_per_day})")
        if user.role == "citizen" and len(created) > s.abuse_cases_per_account_day:
            reasons.append(f"{len(created)} applications opened today (usual limit {s.abuse_cases_per_account_day})")
        if reasons:
            over = max(1.0, (msgs or 0) / max(1, s.abuse_messages_per_day),
                       len(created) / max(1, s.abuse_cases_per_account_day))
            out.append(Signal("velocity_account", reasons, min(100, int(SCORES["velocity_account"] * over)),
                              user_id=user_id, district_id=district))
        if user.role == "citizen":
            names = {_name(c.facts) for c in cases} - {""}
            if len(names) > s.abuse_beneficiaries_per_account:
                out.append(Signal("many_beneficiaries", [(f"one account has applications for {len(names)} different "
                                                          "people")],
                                  min(100, SCORES["many_beneficiaries"] + 5 * (len(names) - 1
                                                                                - s.abuse_beneficiaries_per_account)),
                                  user_id=user_id, district_id=district))
            inelig = [c for c in cases if (c.decision or {}).get("outcome") == "ineligible"
                      or (c.risk_state or {}).get("ineligible_snapshot")]
            if len(inelig) >= s.abuse_ineligible_attempts:
                out.append(Signal("repeated_ineligible", [(f"{len(inelig)} applications found ineligible on this "
                                                           "account")],
                                  min(100, SCORES["repeated_ineligible"] + 5 * (len(inelig)
                                                                                - s.abuse_ineligible_attempts)),
                                  user_id=user_id, case_id=inelig[0].id, district_id=district))
        return out

    async def csc_signals(self, day: date | None = None) -> list[Signal]:
        start, end = _day_bounds(day or utcnow().date())
        async with self.repo.sessions() as db:
            rows = (await db.execute(select(Case.csc_id, Case.district_id, func.count(Case.id)).where(
                Case.client_id.is_not(None), Case.created_at >= start, Case.created_at < end)
                .group_by(Case.csc_id, Case.district_id))).all()
        out = []
        for csc_id, district_id, n in rows:
            if csc_id and n > self.s.abuse_cases_per_csc_day:
                out.append(Signal("velocity_csc", [(f"centre {csc_id} opened {n} applications today (usual limit "
                                                    f"{self.s.abuse_cases_per_csc_day})")],
                                  min(100, int(SCORES["velocity_csc"] * n / max(1, self.s.abuse_cases_per_csc_day))),
                                  excerpt=csc_id, district_id=district_id, key=csc_id))
        return out

    # ------------------------------------------------------------------ flags
    async def raise_flags(self, signals: list[Signal]) -> list[str]:
        """Open one flag per (kind, subject) at a time; an open flag of the same kind is updated, not duplicated."""
        ids: list[str] = []
        if not signals:
            return ids
        async with self.repo.sessions() as db:
            for sg in signals:
                q = select(Flag).where(Flag.kind == sg.kind, Flag.status == "open")
                q = q.where(Flag.user_id == sg.user_id) if sg.user_id else q.where(Flag.user_id.is_(None),
                                                                                   Flag.excerpt == sg.excerpt)
                existing = (await db.execute(q.limit(1))).scalar()
                if existing is not None:
                    existing.score = max(existing.score or 0, sg.score)
                    existing.reasons = list(dict.fromkeys([*(existing.reasons or []), *sg.reasons]))[-10:]
                    ids.append(existing.id)
                    continue
                flag = Flag(user_id=sg.user_id, client_id=sg.client_id, case_id=sg.case_id,
                            district_id=sg.district_id, kind=sg.kind, score=sg.score, reasons=sg.reasons,
                            excerpt=sg.excerpt)
                db.add(flag)
                await db.flush()
                ids.append(flag.id)
            await db.commit()
        for sg, fid in zip(signals, ids, strict=False):
            await self.repo.append_subject("flag", fid, "abuse_signal", "agent:abuse",
                                           {"kind": sg.kind, "score": sg.score, "reasons": sg.reasons})
        return ids

    # ------------------------------------------------------------------ hooks
    async def on_message(self, user: Any, text: str, case_id: str | None = None, client_id: str | None = None,
                         district_id: str | None = None) -> list[str]:
        if user is None or getattr(user, "legacy", False):
            return []
        try:
            sigs = text_signals(text)
            if sigs and not (district_id or user.district_id) and case_id:  # route the flag to a district officer
                case = await self.repo.get_case(case_id)
                district_id = case.district_id if case is not None else None
            for sg in sigs:
                sg.user_id, sg.case_id, sg.client_id = user.id, case_id, client_id
                sg.district_id = district_id or user.district_id
            sigs += [s for s in await self.account_signals(user.id) if s.kind == "velocity_account"]
            return await self.raise_flags(sigs)
        except Exception:  # detection must never break the chat
            log.exception("abuse signals failed")
            return []

    async def on_case_created(self, user: Any) -> list[str]:
        if user is None or getattr(user, "legacy", False):
            return []
        try:
            sigs = await self.account_signals(user.id)
            if user.role == "csc_operator":
                sigs += [s for s in await self.csc_signals() if s.key == user.csc_id]
            return await self.raise_flags(sigs)
        except Exception:
            log.exception("abuse signals failed")
            return []

    async def scan(self, days: int = 1) -> dict[str, Any]:
        """Everyone active recently (logged in, sent messages or opened a case in the last `days`)."""
        since = utcnow() - timedelta(days=days)
        async with self.repo.sessions() as db:
            active = {u for (u,) in (await db.execute(select(User.id).where(User.last_login_at >= since))).all()}
            active |= {u for (u,) in (await db.execute(select(UsageCounter.user_id).where(
                UsageCounter.day >= since.date()))).all()}
            active |= {u for (u,) in (await db.execute(select(Case.owner_user_id).where(
                Case.created_at >= since, Case.owner_user_id.is_not(None)))).all()}
        signals: list[Signal] = []
        for uid in sorted(active):
            signals += await self.account_signals(uid)
        signals += await self.csc_signals()
        ids = await self.raise_flags(signals)
        return {"users_scanned": len(active), "signals": len(signals), "flags": ids}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=utcnow().tzinfo)
