"""Status clock and application lifecycle (CONTRACT.md section 3).

submitted --2 days--> under_review --at day 4--> query_raised --(citizen responds)--> under_review
--1 day--> approved --2 more days--> completed.

The clock is real time plus a stored offset (POST /dev/clock/advance moves it forward).
Every status change is recorded in status_history and returned so the caller can send webhooks.
"""

from __future__ import annotations

import time
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .forms import QUERY_TEXT
from .models import Application, ClockState, utcnow
from .state import PortalState

UNDER_REVIEW_AFTER = 2.0
QUERY_AFTER = 4.0
APPROVED_AFTER_RESPONSE = 1.0
COMPLETED_AFTER_RESPONSE = 3.0

STATUS_LABELS = {
    "draft": "Draft",
    "submitted": "Submitted",
    "under_review": "Under review",
    "query_raised": "Query raised",
    "approved": "Approved",
    "completed": "Completed",
    "rejected": "Rejected",
}


async def clock_offset(db: AsyncSession) -> float:
    row = await db.get(ClockState, 1)
    return row.offset_days if row else 0.0


async def clock_day(db: AsyncSession) -> float:
    return time.time() / 86400 + await clock_offset(db)


def expected_path(app: Application, now_day: float) -> list[str]:
    if app.state != "submitted" or app.submitted_day is None:
        return []
    elapsed = now_day - app.submitted_day
    path = ["submitted"]
    if elapsed >= UNDER_REVIEW_AFTER:
        path.append("under_review")
    if elapsed >= QUERY_AFTER:
        path.append("query_raised")
        if app.query_responded_day is not None:
            path.append("under_review")
            since = now_day - app.query_responded_day
            if since >= APPROVED_AFTER_RESPONSE:
                path.append("approved")
            if since >= COMPLETED_AFTER_RESPONSE:
                path.append("completed")
    return path


def advance(app: Application, now_day: float) -> list[str]:
    """Bring app.status up to date. Returns the list of new statuses (in order)."""
    if app.status == "rejected":
        return []
    path = expected_path(app, now_day)
    history = list(app.status_history or [])
    new = path[len(history):]
    if not new:
        return []
    for status in new:
        history.append({"status": status, "at": utcnow().isoformat(timespec="seconds"), "day": round(now_day, 3)})
        if status == "query_raised" and not app.query_text:
            app.query_text = QUERY_TEXT.get(app.service_code, "Please confirm your details.")
    app.status_history = history
    app.status = path[-1]
    app.updated_at = utcnow()
    return new


async def refresh(db: AsyncSession, state: PortalState, apps: Sequence[Application]) -> None:
    """Advance statuses, commit, then fire status_changed webhooks (never blocks)."""
    now_day = await clock_day(db)
    changed: list[tuple[Application, list[str]]] = []
    for app in apps:
        new = advance(app, now_day)
        if new:
            changed.append((app, new))
    if not changed:
        return
    await db.commit()
    for app, statuses in changed:
        for status in statuses:
            snapshot = _Snapshot(app.draft_ref, app.arn, status, app.service_code)
            state.webhooks.emit("application.status_changed", snapshot)


async def refresh_all(db: AsyncSession, state: PortalState) -> int:
    apps = (await db.scalars(select(Application).where(Application.state == "submitted"))).all()
    before = sum(len(a.status_history or []) for a in apps)
    await refresh(db, state, apps)
    return sum(len(a.status_history or []) for a in apps) - before


class _Snapshot:
    __slots__ = ("draft_ref", "arn", "status", "service_code")

    def __init__(self, draft_ref: str, arn: str | None, status: str, service_code: str) -> None:
        self.draft_ref = draft_ref
        self.arn = arn
        self.status = status
        self.service_code = service_code
