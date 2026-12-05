"""Case repository and hash-chained, append-only audit log."""
from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.security.masking import mask_payload
from app.store.models import AuditEvent, Base, Case, utcnow

GENESIS = "0" * 64


def _hash(prev: str, case_id: str, kind: str, actor: str, payload: dict[str, Any], ts: datetime) -> str:
    body = json.dumps(
        {"prev": prev, "case": case_id, "kind": kind, "actor": actor, "payload": payload, "ts": ts.isoformat()},
        sort_keys=True, default=str,
    )
    return hashlib.sha256(body.encode()).hexdigest()


class Repo:
    def __init__(self, url: str):
        self.engine: AsyncEngine = create_async_engine(url)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        # Appending reads the case's last hash then inserts: concurrent appends for one case (an operator
        # action and the agent awaiting it) would both chain to the same parent. One writer per case at a
        # time; sufficient for the single-instance deployment (scale-out needs a row lock in Postgres).
        self._append_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def init(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self.engine.dispose()

    # --- cases -------------------------------------------------------------
    async def create_case(self, csc_id: str = "CSC-DEMO-001") -> Case:
        case = Case(id=f"C{secrets.randbelow(10**6):06d}", csc_id=csc_id, facts={}, documents={})
        async with self.sessions() as s:
            s.add(case)
            await s.commit()
        await self.append(case.id, "case_created", "system", {"csc_id": csc_id})
        return case

    async def get_case(self, case_id: str) -> Case | None:
        async with self.sessions() as s:
            return await s.get(Case, case_id)

    async def update_case(self, case_id: str, **fields: Any) -> Case:
        async with self.sessions() as s:
            case = await s.get(Case, case_id)
            if case is None:
                raise KeyError(case_id)
            for k, v in fields.items():
                setattr(case, k, v)
            case.updated_at = utcnow()
            await s.commit()
            return case

    async def list_cases(self, limit: int = 100) -> list[Case]:
        async with self.sessions() as s:
            rows = await s.execute(select(Case).order_by(Case.created_at.desc()).limit(limit))
            return list(rows.scalars())

    async def cases_due(self, now: datetime) -> list[Case]:
        async with self.sessions() as s:
            rows = await s.execute(select(Case).where(Case.next_check_at.is_not(None), Case.next_check_at <= now))
            return list(rows.scalars())

    # --- audit (append-only) -------------------------------------------------
    async def append(self, case_id: str, kind: str, actor: str, payload: dict[str, Any], note: str | None = None) -> AuditEvent:
        safe = mask_payload(payload)
        async with self._append_locks[case_id], self.sessions() as s:
            last = await s.execute(
                select(AuditEvent.hash).where(AuditEvent.case_id == case_id).order_by(AuditEvent.seq.desc()).limit(1)
            )
            prev = last.scalar() or GENESIS
            ts = utcnow()
            ev = AuditEvent(case_id=case_id, ts=ts, kind=kind, actor=actor, payload=safe, prev_hash=prev,
                            hash=_hash(prev, case_id, kind, actor, safe, ts), note=note)
            s.add(ev)
            await s.commit()
            return ev

    async def events(self, case_id: str) -> list[AuditEvent]:
        async with self.sessions() as s:
            rows = await s.execute(select(AuditEvent).where(AuditEvent.case_id == case_id).order_by(AuditEvent.seq))
            return list(rows.scalars())

    async def verify_chain(self, case_id: str) -> bool:
        prev = GENESIS
        for ev in await self.events(case_id):
            ts = ev.ts if ev.ts.tzinfo else ev.ts.replace(tzinfo=utcnow().tzinfo)
            if ev.prev_hash != prev or ev.hash != _hash(prev, ev.case_id, ev.kind, ev.actor, ev.payload, ts):
                return False
            prev = ev.hash
        return True


async def session_scope(repo: Repo) -> AsyncSession:  # pragma: no cover - convenience
    return repo.sessions()
