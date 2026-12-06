from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# JSON on SQLite, JSONB on Postgres (indexable, compact).
JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Case(Base):
    __tablename__ = "cases"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    csc_id: Mapped[str] = mapped_column(String(32), default="CSC-DEMO-001")
    status: Mapped[str] = mapped_column(String(32), default="intake")
    scheme: Mapped[str | None] = mapped_column(String(16))
    language: Mapped[str | None] = mapped_column(String(16))
    facts: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    # Legacy per-case document map (prototype flow). Vakriti 2.0 documents are rows in `documents`.
    documents: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    decision: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    arn: Mapped[str | None] = mapped_column(String(64))
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    portal_status: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    # Vakriti 2.0 (all nullable so prototype rows stay valid)
    owner_user_id: Mapped[str | None] = mapped_column(String(32), index=True)
    client_id: Mapped[str | None] = mapped_column(String(32), index=True)
    district_id: Mapped[str | None] = mapped_column(String(32), index=True)
    channel: Mapped[str | None] = mapped_column(String(16))  # app | csc | whatsapp | ivr | voice
    scheme_version: Mapped[str | None] = mapped_column(String(48))
    risk_score: Mapped[int | None] = mapped_column(Integer)
    risk_reasons: Mapped[list[Any] | None] = mapped_column(JSONType)
    risk_state: Mapped[dict[str, Any] | None] = mapped_column(JSONType)  # check bookkeeping (ineligible snapshot..)
    hold_prev_status: Mapped[str | None] = mapped_column(String(32))


class AuditEvent(Base):
    """Append-only. The store exposes no update/delete path for this table."""

    __tablename__ = "audit_events"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Nullable since 2.0: events about a user, client or security incident have a subject instead of a case.
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id"), index=True, nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(48))
    actor: Mapped[str] = mapped_column(String(32))  # citizen | operator | agent:<name> | system
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text)
    subject_type: Mapped[str | None] = mapped_column(String(24), index=True)  # user | client | security | ...
    subject_id: Mapped[str | None] = mapped_column(String(64), index=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(32), index=True)


# ---------------------------------------------------------------- agent memory
class SemanticFact(Base):
    """Semantic memory, local backend: what the agents *know* (scheme facts, package rates, glossary, lessons).
    In GCP these live in Firestore + Vertex AI Vector Search (app/memory/gcp.py)."""

    __tablename__ = "memory_semantic"
    __table_args__ = (UniqueConstraint("namespace", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    namespace: Mapped[str] = mapped_column(String(32), index=True)  # scheme | package | hospital | glossary | lesson
    key: Mapped[str] = mapped_column(String(128))
    value: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    text: Mapped[str] = mapped_column(Text, default="")  # searchable description
    embedding: Mapped[list[float] | None] = mapped_column(JSONType)  # of key + text (local backend only)
    source: Mapped[str] = mapped_column(String(64), default="seed")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Episode(Base):
    """Episodic memory: what *happened* — one row per harness step (agent, action, outcome, lesson)."""

    __tablename__ = "memory_episodic"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str | None] = mapped_column(String(32), index=True)
    agent: Mapped[str] = mapped_column(String(48), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    outcome: Mapped[str] = mapped_column(String(16))  # commit | degraded | escalate | human | denied
    summary: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    trace_id: Mapped[str] = mapped_column(String(32), default="")
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Procedure(Base):
    """Procedural memory: *how* to do something that worked before (e.g. a healed portal selector)."""

    __tablename__ = "memory_procedural"
    __table_args__ = (UniqueConstraint("skill", "trigger"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    skill: Mapped[str] = mapped_column(String(64), index=True)
    trigger: Mapped[str] = mapped_column(String(128))
    steps: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    successes: Mapped[int] = mapped_column(Integer, default=0)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
