"""Scoped loaders: fetch a resource, 404 if missing, 403 (authorize) if outside the user's scope."""
from __future__ import annotations

import json
from typing import Any

from app.auth.errors import not_found
from app.auth.policy import Scope, authorize
from app.auth.users import AuthUser
from app.core import core
from app.store.entities import Client, Conversation, Document, PortalLink
from app.store.models import Case


async def load_client(client_id: str, user: AuthUser, action: str = "read") -> Client:
    async with core.repo.sessions() as s:
        client = await s.get(Client, client_id)
    if client is None or client.deleted_at is not None:
        raise not_found("client")
    authorize(user, action, client)
    return client


async def load_case(case_id: str, user: AuthUser, action: str = "read") -> Case:
    case = await core.repo.get_case(case_id)
    if case is None:
        raise not_found("case")
    authorize(user, action, case)
    await ensure_scheme_loaded(case)
    return case


async def ensure_scheme_loaded(case: Case) -> None:
    """A case pinned to a scheme version another instance published: reload the registry once (never fall back
    to this instance's active version)."""
    if case.client_id and case.scheme and case.scheme_version and core.registry is not None:
        try:
            await core.registry.get_pinned(case.scheme, case.scheme_version)
        except KeyError:
            pass  # an unknown or non-public scheme: the case services handle a missing scheme


def scope_for_conversation(conv: Conversation, client: Client | None, case: Case | None) -> Scope:
    src = client or case
    return Scope(owner_user_id=getattr(src, "owner_user_id", None), csc_id=getattr(src, "csc_id", None),
                 district_id=getattr(src, "district_id", None), kind="conversation", id=conv.id)


async def load_conversation(conv_id: str, user: AuthUser, action: str = "read") -> tuple[Conversation, Client | None]:
    async with core.repo.sessions() as s:
        conv = await s.get(Conversation, conv_id)
        client = await s.get(Client, conv.client_id) if conv is not None and conv.client_id else None
    if conv is None:
        raise not_found("conversation")
    case = await core.repo.get_case(conv.case_id) if conv.case_id and client is None else None
    authorize(user, action, scope_for_conversation(conv, client, case))
    return conv, client


async def load_document(doc_id: str, user: AuthUser, action: str = "read") -> Document:
    async with core.repo.sessions() as s:
        doc = await s.get(Document, doc_id)
        client = await s.get(Client, doc.client_id) if doc is not None and doc.client_id else None
    if doc is None or doc.deleted_at is not None:
        raise not_found("document")
    authorize(user, action, client if client is not None else await core.repo.get_case(doc.case_id or ""))
    return doc


async def load_link(link_id: str, user: AuthUser, action: str = "read") -> PortalLink:
    async with core.repo.sessions() as s:
        link = await s.get(PortalLink, link_id)
        client = await s.get(Client, link.client_id) if link is not None else None
    if link is None or client is None:
        raise not_found("portal link")
    authorize(user, action, client)
    return link


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
