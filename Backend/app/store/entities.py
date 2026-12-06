"""Vakriti 2.0 tables (users, clients, consents, conversations, documents, portal links/drafts, persisted
proposals and checkpoints, scheme versions, policies, imports, flags, usage, devices, notifications, jobs).

Every new row has a ULID primary key (unguessable, sortable). JSON columns are JSONB on Postgres.
Imported by app.store.repo so `Base.metadata` (create_all, Alembic) always sees these tables.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, Float, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.ids import new_id
from app.store.models import Base, JSONType, utcnow


def _id() -> Mapped[str]:
    return mapped_column(String(32), primary_key=True, default=new_id)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- identity and scope
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = _id()
    firebase_uid: Mapped[str | None] = mapped_column(String(128), unique=True)
    role: Mapped[str] = mapped_column(String(24), index=True)  # citizen | csc_operator | district_officer | platform_admin
    name: Mapped[str | None] = mapped_column(String(128))
    phone: Mapped[str | None] = mapped_column(String(20), index=True)
    email: Mapped[str | None] = mapped_column(String(254), index=True)
    language: Mapped[str] = mapped_column(String(8), default="en")
    district_id: Mapped[str | None] = mapped_column(String(32), index=True)
    csc_id: Mapped[str | None] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | blocked | deleted
    self_client_id: Mapped[str | None] = mapped_column(String(32))
    step_up_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class District(Base):
    __tablename__ = "districts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # D-NORTH
    name: Mapped[str] = mapped_column(String(128))
    state: Mapped[str] = mapped_column(String(8), default="DS")


class CscCentre(Base):
    __tablename__ = "csc_centres"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # CSC-N-001
    name: Mapped[str] = mapped_column(String(128))
    district_id: Mapped[str] = mapped_column(String(32), index=True)


class Client(Base):
    """A person being helped: a citizen's own profile ("self") or a CSC's walk-in client."""

    __tablename__ = "clients"

    id: Mapped[str] = _id()
    name: Mapped[str | None] = mapped_column(String(128))
    phone: Mapped[str | None] = mapped_column(String(20), index=True)
    language: Mapped[str] = mapped_column(String(8), default="en")
    district_id: Mapped[str | None] = mapped_column(String(32), index=True)
    csc_id: Mapped[str | None] = mapped_column(String(32), index=True)
    owner_user_id: Mapped[str | None] = mapped_column(String(32), index=True)  # citizen owning a self client
    created_by: Mapped[str | None] = mapped_column(String(32))
    profile: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = _created()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Consent(Base):
    __tablename__ = "consents"

    id: Mapped[str] = _id()
    client_id: Mapped[str] = mapped_column(String(32), index=True)
    purpose: Mapped[str] = mapped_column(String(24))  # assist | portal_draft | wa_import | notify
    granted: Mapped[bool] = mapped_column(Boolean, default=True)
    language: Mapped[str] = mapped_column(String(8), default="en")
    text_version: Mapped[str] = mapped_column(String(32), default="v1")
    granted_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- conversations
class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = _id()
    client_id: Mapped[str | None] = mapped_column(String(32), index=True)
    case_id: Mapped[str | None] = mapped_column(String(32), index=True)
    user_id: Mapped[str | None] = mapped_column(String(32), index=True)  # who opened it
    state: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)  # assistant bookkeeping (pending field..)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("conversation_id", "seq"),
                      UniqueConstraint("conversation_id", "idempotency_key"))

    id: Mapped[str] = _id()
    conversation_id: Mapped[str] = mapped_column(String(32), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(12))  # user | assistant | system
    modality: Mapped[str] = mapped_column(String(12), default="text")  # text | voice_note | live
    text: Mapped[str] = mapped_column(Text, default="")
    audio_uri: Mapped[str | None] = mapped_column(String(512))
    cards: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    tool_data: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    tokens: Mapped[int | None] = mapped_column(Integer)
    idempotency_key: Mapped[str | None] = mapped_column(String(64))
    user_id: Mapped[str | None] = mapped_column(String(32))
    reply_to: Mapped[str | None] = mapped_column(String(32))  # assistant message -> user message id
    created_at: Mapped[datetime] = _created()


class FactSource(Base):
    """Where each case fact came from (and what it replaced): the evidence trail for fact-shopping checks."""

    __tablename__ = "fact_sources"

    id: Mapped[str] = _id()
    case_id: Mapped[str] = mapped_column(String(32), index=True)
    field: Mapped[str] = mapped_column(String(64))
    value: Mapped[Any] = mapped_column(JSONType)
    previous: Mapped[Any] = mapped_column(JSONType, nullable=True)
    source: Mapped[str] = mapped_column(String(24))  # assistant | operator | document | import | readback
    actor_user_id: Mapped[str | None] = mapped_column(String(32))
    message_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- documents
class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = _id()
    client_id: Mapped[str | None] = mapped_column(String(32), index=True)
    case_id: Mapped[str | None] = mapped_column(String(32), index=True)
    doc_type: Mapped[str] = mapped_column(String(48))
    status: Mapped[str] = mapped_column(String(24))  # verified | needs_retake | unreadable | check_unavailable
    mime: Mapped[str] = mapped_column(String(64), default="application/pdf")
    original_mime: Mapped[str | None] = mapped_column(String(64))
    bytes: Mapped[int] = mapped_column(Integer, default=0)
    original_bytes: Mapped[int | None] = mapped_column(Integer)
    pages: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)  # of the uploaded original
    phash: Mapped[str | None] = mapped_column(String(32), index=True)  # perceptual hash (images / page 1)
    uri: Mapped[str | None] = mapped_column(String(512))
    holder_name: Mapped[str | None] = mapped_column(String(128))
    extracted: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    issues: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    source: Mapped[str] = mapped_column(String(24), default="app")
    uploaded_by: Mapped[str | None] = mapped_column(String(32))
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- portal
class PortalLink(Base):
    """A citizen's delegated (draft-only) link to the demo portal. No portal password is ever stored."""

    __tablename__ = "portal_links"

    id: Mapped[str] = _id()
    client_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str | None] = mapped_column(String(32), index=True)  # who linked it
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | active | revoked | failed
    oauth_state: Mapped[str | None] = mapped_column(String(64), unique=True)
    code_verifier_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    redirect_uri: Mapped[str | None] = mapped_column(String(512))
    refresh_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    scopes: Mapped[str | None] = mapped_column(String(128))
    portal_user_ref: Mapped[str | None] = mapped_column(String(64))
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PortalDraft(Base):
    __tablename__ = "portal_drafts"

    id: Mapped[str] = _id()
    case_id: Mapped[str] = mapped_column(String(32), index=True)
    link_id: Mapped[str | None] = mapped_column(String(32))
    service_code: Mapped[str] = mapped_column(String(16))
    draft_ref: Mapped[str] = mapped_column(String(32), unique=True)
    state: Mapped[str] = mapped_column(String(24), default="draft")
    arn: Mapped[str | None] = mapped_column(String(48), index=True)
    status: Mapped[str] = mapped_column(String(24), default="draft")
    portal_url: Mapped[str | None] = mapped_column(String(512))
    left_for_citizen: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------- Guardian + HITL persistence
class ProposalRow(Base):
    __tablename__ = "proposals"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(48))
    changes: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    readback: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(String(24), index=True)
    version: Mapped[int] = mapped_column(Integer, default=0)  # compare-and-set counter
    audience: Mapped[str] = mapped_column(String(16), default="operator")  # citizen | operator | officer
    left_for_citizen: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class HitlRow(Base):
    __tablename__ = "hitl_requests"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    audience: Mapped[str] = mapped_column(String(16), default="operator")
    prompt: Mapped[str] = mapped_column(Text, default="")
    context: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | resolved | cancelled
    resolution: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    resolved_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- schemes and policies
class SchemeVersion(Base):
    __tablename__ = "scheme_versions"
    __table_args__ = (UniqueConstraint("code", "version"),)

    id: Mapped[str] = _id()
    code: Mapped[str] = mapped_column(String(16), index=True)
    version: Mapped[str] = mapped_column(String(48))
    status: Mapped[str] = mapped_column(String(16), default="active")  # draft | active | retired
    body: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)  # the parsed scheme YAML
    source: Mapped[str] = mapped_column(String(64), default="yaml")  # yaml | policy:<id> | rollback
    created_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Policy(Base):
    __tablename__ = "policies"

    id: Mapped[str] = _id()
    title: Mapped[str] = mapped_column(String(256))
    scheme_code: Mapped[str | None] = mapped_column(String(16))
    district_id: Mapped[str | None] = mapped_column(String(32))
    uri: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(16), default="processing")  # processing|ready|published|failed
    summary: Mapped[str | None] = mapped_column(Text)
    proposed_version: Mapped[str | None] = mapped_column(String(48))
    proposed_body: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    rules_diff: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    golden: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    uploaded_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PolicyChunk(Base):
    """Approved policy text for grounded Q&A. Embeddings: JSON here; pgvector column added on Postgres later."""

    __tablename__ = "policy_chunks"

    id: Mapped[str] = _id()
    policy_id: Mapped[str] = mapped_column(String(32), index=True)
    scheme_code: Mapped[str | None] = mapped_column(String(16), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="")
    embedding: Mapped[list[float] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = _created()


class WhatsappImport(Base):
    """M11 (built by the imports module): a client's WhatsApp chat export, reviewed item by item."""

    __tablename__ = "whatsapp_imports"

    id: Mapped[str] = _id()
    client_id: Mapped[str] = mapped_column(String(32), index=True)
    case_id: Mapped[str | None] = mapped_column(String(32))
    uploaded_by: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="processing")  # processing | ready | failed
    date_from: Mapped[date | None] = mapped_column(Date)
    date_to: Mapped[date | None] = mapped_column(Date)
    sender: Mapped[str | None] = mapped_column(String(128))
    uri: Mapped[str | None] = mapped_column(String(512))
    summary: Mapped[str | None] = mapped_column(Text)
    needs: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    items: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- abuse and security
class Flag(Base):
    __tablename__ = "flags"

    id: Mapped[str] = _id()
    user_id: Mapped[str | None] = mapped_column(String(32), index=True)
    client_id: Mapped[str | None] = mapped_column(String(32))
    case_id: Mapped[str | None] = mapped_column(String(32), index=True)
    district_id: Mapped[str | None] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    score: Mapped[int] = mapped_column(Integer, default=0)
    reasons: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    excerpt: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open | resolved | dismissed
    resolution: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    resolved_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AccountBlock(Base):
    __tablename__ = "account_blocks"

    id: Mapped[str] = _id()
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    reason: Mapped[str] = mapped_column(Text)
    blocked_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _created()
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lifted_by: Mapped[str | None] = mapped_column(String(32))
    lift_reason: Mapped[str | None] = mapped_column(Text)


class UsageCounter(Base):
    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("user_id", "day", "kind"),)

    id: Mapped[str] = _id()
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    day: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(24))  # messages | live_seconds | voice_notes | uploads
    count: Mapped[float] = mapped_column(Float, default=0)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (UniqueConstraint("user_id", "push_token"),)

    id: Mapped[str] = _id()
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    push_token: Mapped[str] = mapped_column(String(512))
    platform: Mapped[str] = mapped_column(String(16), default="android")
    created_at: Mapped[datetime] = _created()
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = _id()
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    client_id: Mapped[str | None] = mapped_column(String(32))
    case_id: Mapped[str | None] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(256), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    channels: Mapped[list[Any]] = mapped_column(JSONType, default=list)  # in_app, push, whatsapp
    created_at: Mapped[datetime] = _created()
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Job(Base):
    """Background work (portal drafts, imports, policy extraction). Runs in-process locally, Cloud Tasks in cloud."""

    __tablename__ = "jobs"

    id: Mapped[str] = _id()
    kind: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # queued|running|done|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    dedupe_key: Mapped[str | None] = mapped_column(String(96), index=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
