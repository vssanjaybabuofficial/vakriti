"""Case repository and hash-chained, append-only audit log."""
from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.ids import new_id
from app.security.masking import mask_payload
from app.store import entities  # noqa: F401  (registers the 2.0 tables on Base.metadata)
from app.store.models import AuditEvent, Base, Case, utcnow

GENESIS = "0" * 64


def _hash(prev: str, case_id: str, kind: str, actor: str, payload: dict[str, Any], ts: datetime) -> str:
    body = json.dumps(
        {"prev": prev, "case": case_id, "kind": kind, "actor": actor, "payload": payload, "ts": ts.isoformat()},
        sort_keys=True, default=str,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def _legacy_schema(conn: Any) -> tuple[bool, bool]:
    from sqlalchemy import inspect

    insp = inspect(conn)
    if not insp.has_table("cases"):
        return False, False
    cols = {c["name"] for c in insp.get_columns("cases")}
    return "client_id" not in cols, insp.has_table("alembic_version")


def _alembic_upgrade(url: str, stamp_baseline: bool) -> None:
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["skip_logging"] = True
    if stamp_baseline:
        command.stamp(cfg, "0001_baseline")
    command.upgrade(cfg, "head")


# Staff scoping units. D-NORTH / D-SOUTH are the original ids, kept because they are in issued tokens and Firebase claims.
REFERENCE_DISTRICTS = (("D-NORTH", "Chennai"), ("D-SOUTH", "Chengalpattu"))
REFERENCE_CENTRES = (("CSC-N-001", "T. Nagar e-Sevai", "D-NORTH"), ("CSC-S-001", "Chengalpattu Bus Stand e-Sevai", "D-SOUTH"))

class Repo:
    def __init__(self, url: str):
        self.url = url
        self.engine: AsyncEngine = create_async_engine(url)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        # Appending reads the case's last hash then inserts: concurrent appends for one case (an operator
        # action and the agent awaiting it) would both chain to the same parent. One writer per case at a
        # time; sufficient for the single-instance deployment (scale-out needs a row lock in Postgres).
        self._append_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def init(self) -> None:
        """create_all: tests and first local start. Deployed databases are managed by Alembic (migrations/).

        A prototype database (a `cases` table without the 2.0 columns) is upgraded in place with Alembic first
        (stamp 0001_baseline, then upgrade head), so an existing local vakriti.db keeps working."""
        async with self.engine.connect() as conn:
            legacy, versioned = await conn.run_sync(_legacy_schema)
        if legacy:
            await asyncio.to_thread(_alembic_upgrade, self.url, not versioned)
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await self.seed_reference()

    async def seed_reference(self) -> None:
        """Districts and CSC centres staff are scoped to (contract section 1). Idempotent; it also renames rows
        made before the move from the old North/South names. The ids stay: they are in issued tokens."""
        from app.store.entities import CscCentre, District

        async with self.sessions() as s:
            for did, name in REFERENCE_DISTRICTS:
                row = await s.get(District, did)
                if row is None:
                    s.add(District(id=did, name=name, state="DS"))
                elif row.name != name:
                    row.name = name
            for cid, name, did in REFERENCE_CENTRES:
                row = await s.get(CscCentre, cid)
                if row is None:
                    s.add(CscCentre(id=cid, name=name, district_id=did))
                elif row.name != name:
                    row.name = name
            await s.commit()

    @property
    def is_postgres(self) -> bool:
        return self.engine.dialect.name == "postgresql"

    async def close(self) -> None:
        await self.engine.dispose()

    # --- cases -------------------------------------------------------------
    async def create_case(self, csc_id: str = "CSC-DEMO-001", **fields: Any) -> Case:
        """New cases get an unguessable ULID; VAKRITI_CASE_ID_FORMAT=legacy restores the old C123456 ids."""
        from app.config import get_settings

        legacy = get_settings().case_id_format == "legacy"
        case_id = f"C{secrets.randbelow(10**6):06d}" if legacy else new_id()
        case = Case(id=case_id, csc_id=csc_id, facts={}, documents={}, **fields)
        async with self.sessions() as s:
            s.add(case)
            await s.commit()
        await self.append(case.id, "case_created", "system",
                          {"csc_id": csc_id, **{k: v for k, v in fields.items()
                                                if k in {"client_id", "scheme", "channel", "district_id"}}},
                          actor_user_id=fields.get("owner_user_id"))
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
        """Prototype cases due for the scraping tracker. 2.0 cases (with a client) are synced by PortalSync (the
        portal webhook, polling GET /api/v1/applications as a fallback), never scraped."""
        async with self.sessions() as s:
            rows = await s.execute(select(Case).where(Case.next_check_at.is_not(None), Case.next_check_at <= now,
                                                      Case.client_id.is_(None)))
            return list(rows.scalars())

    # --- audit (append-only) -------------------------------------------------
    async def append(self, case_id: str | None, kind: str, actor: str, payload: dict[str, Any], note: str | None = None,
                     *, subject_type: str | None = None, subject_id: str | None = None,
                     actor_user_id: str | None = None) -> AuditEvent:
        """Append to a hash chain. Case events chain per case (as before); events without a case chain per
        subject (`<subject_type>:<subject_id>`, e.g. user:01J..., security:<user>)."""
        if case_id is None and not (subject_type and subject_id):
            raise ValueError("an audit event needs a case_id or a subject")
        safe = mask_payload(payload)
        key = case_id if case_id is not None else f"{subject_type}:{subject_id}"
        async with self._append_locks[key], self.sessions() as s:
            if self.is_postgres:  # serialise across instances, not just within this process
                await s.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": key})
            q = select(AuditEvent.hash)
            if case_id is not None:
                q = q.where(AuditEvent.case_id == case_id)
            else:
                q = q.where(AuditEvent.case_id.is_(None), AuditEvent.subject_type == subject_type,
                            AuditEvent.subject_id == subject_id)
            prev = (await s.execute(q.order_by(AuditEvent.seq.desc()).limit(1))).scalar() or GENESIS
            ts = utcnow()
            ev = AuditEvent(case_id=case_id, ts=ts, kind=kind, actor=actor, payload=safe, prev_hash=prev,
                            hash=_hash(prev, key, kind, actor, safe, ts), note=note,
                            subject_type=subject_type, subject_id=subject_id, actor_user_id=actor_user_id)
            s.add(ev)
            await s.commit()
            return ev

    async def append_subject(self, subject_type: str, subject_id: str, kind: str, actor: str,
                             payload: dict[str, Any], actor_user_id: str | None = None) -> AuditEvent:
        return await self.append(None, kind, actor, payload, subject_type=subject_type, subject_id=subject_id,
                                 actor_user_id=actor_user_id)

    async def subject_events(self, subject_type: str, subject_id: str) -> list[AuditEvent]:
        async with self.sessions() as s:
            rows = await s.execute(select(AuditEvent).where(
                AuditEvent.case_id.is_(None), AuditEvent.subject_type == subject_type,
                AuditEvent.subject_id == subject_id).order_by(AuditEvent.seq))
            return list(rows.scalars())

    async def verify_subject_chain(self, subject_type: str, subject_id: str) -> bool:
        prev, key = GENESIS, f"{subject_type}:{subject_id}"
        for ev in await self.subject_events(subject_type, subject_id):
            ts = ev.ts if ev.ts.tzinfo else ev.ts.replace(tzinfo=utcnow().tzinfo)
            if ev.prev_hash != prev or ev.hash != _hash(prev, key, ev.kind, ev.actor, ev.payload, ts):
                return False
            prev = ev.hash
        return True

    async def events(self, case_id: str) -> list[AuditEvent]:
        async with self.sessions() as s:
            rows = await s.execute(select(AuditEvent).where(AuditEvent.case_id == case_id).order_by(AuditEvent.seq))
            return list(rows.scalars())

    async def verify_chain(self, case_id: str) -> bool:
        prev = GENESIS
        for ev in await self.events(case_id):
            ts = ev.ts if ev.ts.tzinfo else ev.ts.replace(tzinfo=utcnow().tzinfo)
            if ev.prev_hash != prev or ev.hash != _hash(prev, ev.case_id or "", ev.kind, ev.actor, ev.payload, ts):
                return False
            prev = ev.hash
        return True


async def session_scope(repo: Repo) -> AsyncSession:  # pragma: no cover - convenience
    return repo.sessions()
