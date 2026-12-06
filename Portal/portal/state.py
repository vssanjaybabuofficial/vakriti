"""Per-app runtime state: DB engine, signer, limiter, chaos, webhook dispatcher.

Nothing here runs at import time. `PortalState.ensure_ready()` initialises the DB lazily (from the
lifespan, or on the first request when the app is mounted in-process without a lifespan).
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from .keys import Signer, make_signer
from .models import Base, ClockState, OAuthClient, User
from .security import RateLimiter, hash_password, hmac_sha256_hex, seed_password_hash, verify_password
from .settings import Settings

log = logging.getLogger("portal")

SEED_USERS = [
    ("U-DEMO0001", "9000000001", "Demo Citizen One"),
    ("U-DEMO0002", "9000000002", "Demo Citizen Two"),
]
SEED_PASSWORD = "demo1234"  # noqa: S105 - documented demo account (CONTRACT.md section 4)
CHAOS_MODES = {"slow", "rename", "expire", "error"}


@dataclass
class Chaos:
    modes: set[str] = field(default_factory=set)
    rate: float = 0.25
    rng: random.Random = field(default_factory=random.Random)
    stats: dict[str, int] = field(
        default_factory=lambda: {"pages": 0, "slow": 0, "error": 0, "rename": 0, "expire": 0}
    )

    def roll(self, mode: str) -> bool:
        return mode in self.modes and self.rng.random() < self.rate


class WebhookDispatcher:
    """Fire-and-forget signed webhooks with retries. Never blocks the user's request.

    Deliveries for one application go out one after another, in the order they were emitted (a clock skip emits
    several statuses at once; independent tasks with retries and backoff could otherwise arrive out of order)."""

    BACKOFF = (0.5, 2.0, 5.0)

    def __init__(self, url: str, secret: str) -> None:
        self.url = url
        self.secret = secret
        self.transport: httpx.AsyncBaseTransport | None = None  # tests inject a receiver here
        self._tasks: set[asyncio.Task[None]] = set()
        self._last: dict[str, asyncio.Task[None]] = {}  # draft_ref -> its latest delivery (the next one waits)
        self.delivered = 0
        self.failed = 0

    def sign(self, body: bytes) -> str:
        return "sha256=" + hmac_sha256_hex(self.secret, body)

    def emit(self, event: str, app: Any) -> None:
        if not self.url:
            return
        payload = {
            "event": event,
            "draft_ref": app.draft_ref,
            "arn": app.arn,
            "status": app.status,
            "service_code": app.service_code,
            "ts": int(time.time()),
        }
        body = json.dumps(payload, separators=(",", ":")).encode()
        key = str(app.draft_ref)
        task = asyncio.get_running_loop().create_task(self._deliver_after(self._last.get(key), event, body))
        self._last[key] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(lambda t, k=key: self._last.pop(k, None) if self._last.get(k) is t else None)

    async def _deliver_after(self, previous: asyncio.Task[None] | None, event: str, body: bytes) -> None:
        if previous is not None and not previous.done():
            await asyncio.wait({previous})  # in order; a failed earlier delivery does not block this one
        await self._deliver(event, body)

    async def _deliver(self, event: str, body: bytes) -> None:
        headers = {
            "Content-Type": "application/json",
            "X-Portal-Signature": self.sign(body),
            "X-Portal-Event": event,
            "X-Portal-Delivery": uuid.uuid4().hex,
        }
        for attempt in range(len(self.BACKOFF) + 1):
            try:
                async with httpx.AsyncClient(transport=self.transport, timeout=5.0) as client:
                    resp = await client.post(self.url, content=body, headers=headers)
                if resp.status_code < 300:
                    self.delivered += 1
                    return
                log.warning("webhook %s got HTTP %s (attempt %d)", event, resp.status_code, attempt + 1)
            except httpx.HTTPError as exc:
                log.warning("webhook %s failed: %s (attempt %d)", event, type(exc).__name__, attempt + 1)
            if attempt < len(self.BACKOFF):
                await asyncio.sleep(self.BACKOFF[attempt])
        self.failed += 1

    async def drain(self) -> None:
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


class PortalState:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.limiter = RateLimiter(settings.rate_limit_per_min)
        self.chaos = Chaos()
        self.webhooks = WebhookDispatcher(settings.vakriti_webhook_url, settings.webhook_secret)
        self._engine: AsyncEngine | None = None
        self._sessionmaker: async_sessionmaker[AsyncSession] | None = None
        self._signer: Signer | None = None
        self._ready = False
        self._lock = asyncio.Lock()

    # ---- database -----------------------------------------------------------------------
    @property
    def sessionmaker(self) -> async_sessionmaker[AsyncSession]:
        assert self._sessionmaker is not None, "PortalState not initialised"
        return self._sessionmaker

    @property
    def signer(self) -> Signer:
        if self._signer is None:
            self._signer = make_signer(self.settings.jwt_kms_key, self.settings.jwt_key_file)
        return self._signer

    async def ensure_ready(self) -> None:
        if self._ready:
            return
        async with self._lock:
            if self._ready:
                return
            url = self.settings.database_url
            kwargs: dict[str, Any] = {}
            if url.startswith("sqlite"):
                if ":memory:" in url:
                    kwargs["poolclass"] = StaticPool
                kwargs["connect_args"] = {"check_same_thread": False}
                db_path = url.split("///", 1)[-1]
                if db_path and ":memory:" not in db_path:
                    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            self._engine = create_async_engine(url, **kwargs)
            self._sessionmaker = async_sessionmaker(self._engine, expire_on_commit=False)
            async with self._engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            await self._seed()
            if not self.settings.bucket:
                await asyncio.to_thread(Path(self.settings.upload_dir).mkdir, parents=True, exist_ok=True)
            self._ready = True

    async def _seed(self) -> None:
        async with self.sessionmaker() as db:
            if self.settings.seed_demo_users:
                for uid, mobile, name in SEED_USERS:
                    existing = await db.scalar(select(User).where(User.mobile == mobile))
                    if existing is None:
                        db.add(User(id=uid, mobile=mobile, name=name, password_hash=seed_password_hash(SEED_PASSWORD)))
            client = await db.get(OAuthClient, self.settings.client_id)
            if client is None:
                db.add(
                    OAuthClient(
                        client_id=self.settings.client_id,
                        name="Vakriti assistant",
                        secret_hash=hash_password(self.settings.client_secret),
                        scopes="draft:write status:read",
                    )
                )
            else:
                if not verify_password(self.settings.client_secret, client.secret_hash):
                    client.secret_hash = hash_password(self.settings.client_secret)
            if await db.get(ClockState, 1) is None:
                db.add(ClockState(id=1, offset_days=0.0))
            await db.commit()

    async def close(self) -> None:
        await self.webhooks.drain()
        if self._engine is not None:
            await self._engine.dispose()
