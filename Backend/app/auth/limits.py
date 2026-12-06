"""Rate limits (per user and per IP), daily quotas (usage_counters) and id-probing detection.

The per-minute limiter is in-process (one instance per Cloud Run container; Cloud Armor / the LB rate-limits
in front for real attacks). Daily quotas are durable rows so they survive restarts and scale-out."""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from datetime import date
from typing import Any

from sqlalchemy import select

from app.auth.errors import api_error
from app.store.entities import Flag, UsageCounter

log = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, per_minute: int, window_s: float = 60.0) -> None:
        self.per_minute, self.window = per_minute, window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str, limit: int | None = None) -> bool:
        """Record one request; False when the key is over its limit in the last window."""
        limit = limit or self.per_minute
        now = time.monotonic()
        q = self._hits[key]
        while q and q[0] <= now - self.window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def check(self, key: str, limit: int | None = None) -> None:
        if not self.hit(key, limit):
            raise api_error(429, "rate_limited", "too many requests; please wait a minute")

    def reset(self) -> None:
        self._hits.clear()


class Usage:
    """Durable daily counters (messages, live voice seconds, voice notes, uploads)."""

    def __init__(self, repo: Any) -> None:
        self.repo = repo

    async def count(self, user_id: str, kind: str, day: date | None = None) -> float:
        async with self.repo.sessions() as s:
            row = (await s.execute(select(UsageCounter).where(
                UsageCounter.user_id == user_id, UsageCounter.day == (day or date.today()),
                UsageCounter.kind == kind))).scalar()
            return row.count if row else 0

    async def consume(self, user_id: str, kind: str, amount: float, limit: float | None) -> float:
        """Add `amount`; raise 429 quota_exceeded (without adding) when it would pass `limit`."""
        today = date.today()
        async with self.repo.sessions() as s:
            row = (await s.execute(select(UsageCounter).where(
                UsageCounter.user_id == user_id, UsageCounter.day == today, UsageCounter.kind == kind))).scalar()
            current = row.count if row else 0
            if limit is not None and current + amount > limit:
                raise api_error(429, "quota_exceeded", f"daily limit reached for {kind}; try again tomorrow")
            if row is None:
                row = UsageCounter(user_id=user_id, day=today, kind=kind, count=0)
                s.add(row)
            row.count = current + amount
            await s.commit()
            return row.count


class ProbeDetector:
    """Many 403/404s on other people's ids from one user = id probing: log a security event and flag once."""

    def __init__(self, threshold: int = 20, window_s: float = 600.0) -> None:
        self.limiter = RateLimiter(threshold, window_s)
        self._flagged: set[str] = set()

    async def denied(self, repo: Any, user_id: str, path: str, status: int) -> None:
        if repo is None or user_id == "legacy":
            return
        try:
            await repo.append_subject("security", user_id, "access_denied", "system",
                                      {"path": path, "status": status}, actor_user_id=user_id)
            if not self.limiter.hit(user_id) and user_id not in self._flagged:
                self._flagged.add(user_id)
                async with repo.sessions() as s:
                    s.add(Flag(user_id=user_id, kind="id_probing", score=70,
                               reasons=[f"many denied requests in 10 minutes (last: {path})"]))
                    await s.commit()
                await repo.append_subject("security", user_id, "id_probing_flagged", "system", {"path": path},
                                          actor_user_id=user_id)
        except Exception:
            log.exception("could not record denied access")
