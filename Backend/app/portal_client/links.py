"""Portal links: start (authorize URL with state + PKCE held server-side), complete (code exchange), refresh with
rotation, revoke, and the new-device pause."""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.auth.errors import api_error
from app.portal_client import pkce
from app.portal_client.client import PortalClient, PortalError
from app.portal_client.crypto import TokenCipher
from app.store.entities import Client, PortalLink
from app.store.models import utcnow

log = logging.getLogger(__name__)
LOCAL_REDIRECTS = ("vakriti://portal-linked", "http://localhost:5173/portal-linked")


def public_link(link: PortalLink) -> dict[str, Any]:
    paused = link.paused_until
    if paused is not None and paused.tzinfo is None:
        paused = paused.replace(tzinfo=utcnow().tzinfo)
    is_paused = link.status == "active" and paused is not None and paused > utcnow()
    return {"id": link.id, "client_id": link.client_id, "status": "paused" if is_paused else link.status,
            "link_status": link.status, "scopes": link.scopes,
            "portal_user_ref": link.portal_user_ref,
            "linked_at": link.linked_at.isoformat() if link.linked_at else None,
            "paused_until": paused.isoformat() if paused and paused > utcnow() else None,
            "revoked_at": link.revoked_at.isoformat() if link.revoked_at else None}


class PortalLinkService:
    def __init__(self, repo: Any, client: PortalClient, cipher: TokenCipher, settings: Any) -> None:
        self.repo, self.client, self.cipher, self.s = repo, client, cipher, settings
        self._access: dict[str, tuple[float, str]] = {}  # link id -> (expires monotonic, access token)

    def allowed_redirects(self) -> set[str]:
        return {self.s.portal_redirect_uri, *LOCAL_REDIRECTS}

    async def start(self, user_id: str, client_id: str, redirect_uri: str | None) -> dict[str, Any]:
        redirect = redirect_uri or self.s.portal_redirect_uri
        if redirect not in self.allowed_redirects():
            raise api_error(422, "bad_redirect_uri", "redirect_uri is not registered for this client")
        verifier, state = pkce.new_verifier(), pkce.new_state()
        link = PortalLink(client_id=client_id, user_id=user_id, status="pending", oauth_state=state,
                          code_verifier_enc=self.cipher.encrypt(verifier), redirect_uri=redirect)
        async with self.repo.sessions() as s:
            s.add(link)
            await s.commit()
        await self.repo.append_subject("client", client_id, "portal_link_started", "citizen", {"link": link.id},
                                       actor_user_id=user_id)
        return {"authorize_url": self.client.authorize_url(state, pkce.challenge(verifier), redirect),
                "link_id": link.id}

    async def pending_by_state(self, state: str) -> PortalLink | None:
        async with self.repo.sessions() as s:
            return (await s.execute(select(PortalLink).where(PortalLink.oauth_state == state,
                                                             PortalLink.status == "pending"))).scalar()

    async def complete(self, user_id: str, code: str, state: str) -> PortalLink:
        link = await self.pending_by_state(state)
        if link is None:
            raise api_error(409, "bad_state", "this link request has expired or was already used")
        if link.created_at is not None:
            created = link.created_at if link.created_at.tzinfo else link.created_at.replace(tzinfo=utcnow().tzinfo)
            if utcnow() - created > timedelta(minutes=15):
                raise api_error(409, "expired", "link request expired; start again")
        verifier = self.cipher.decrypt(link.code_verifier_enc or b"")
        try:
            tok = await self.client.exchange_code(code, verifier, link.redirect_uri or self.s.portal_redirect_uri)
        except PortalError as exc:
            async with self.repo.sessions() as s:
                row = await s.get(PortalLink, link.id)
                row.status, row.oauth_state, row.code_verifier_enc = "failed", None, None
                await s.commit()
            raise api_error(409, "portal_rejected", "the portal did not accept the link") from exc
        async with self.repo.sessions() as s:
            # one active link per client: revoke older ones
            for old in (await s.execute(select(PortalLink).where(PortalLink.client_id == link.client_id,
                                                                 PortalLink.status == "active"))).scalars():
                old.status, old.revoked_at = "revoked", utcnow()
            row = await s.get(PortalLink, link.id)
            row.status, row.linked_at = "active", utcnow()
            row.oauth_state, row.code_verifier_enc = None, None  # one-time
            row.refresh_token_enc = self.cipher.encrypt(tok["refresh_token"])
            row.scopes = tok.get("scope")
            row.portal_user_ref = str(tok.get("portal_user_ref") or "") or None
            await s.commit()
            link = row
        self._remember_access(link.id, tok)
        await self.repo.append_subject("client", link.client_id, "portal_linked", "citizen",
                                       {"link": link.id, "scopes": link.scopes}, actor_user_id=user_id)
        return link

    def _remember_access(self, link_id: str, tok: dict[str, Any]) -> None:
        if tok.get("access_token"):
            ttl = float(tok.get("expires_in") or 900)
            self._access[link_id] = (time.monotonic() + max(30.0, ttl - 60), tok["access_token"])

    async def get(self, link_id: str) -> PortalLink | None:
        async with self.repo.sessions() as s:
            return await s.get(PortalLink, link_id)

    async def list(self, client_id: str) -> list[PortalLink]:
        async with self.repo.sessions() as s:
            rows = await s.execute(select(PortalLink).where(PortalLink.client_id == client_id,
                                                            PortalLink.status.in_(["active", "revoked"]))
                                   .order_by(PortalLink.created_at.desc()))
            return list(rows.scalars())

    async def active_for(self, client_id: str) -> PortalLink | None:
        async with self.repo.sessions() as s:
            return (await s.execute(select(PortalLink).where(PortalLink.client_id == client_id,
                                                             PortalLink.status == "active")
                                    .order_by(PortalLink.linked_at.desc()))).scalar()

    @staticmethod
    def is_paused(link: PortalLink) -> bool:
        until = link.paused_until
        if until is None:
            return False
        if until.tzinfo is None:
            until = until.replace(tzinfo=utcnow().tzinfo)
        return until > utcnow()

    async def access_token(self, link: PortalLink) -> str:
        """A valid access token: cached, else a refresh. Refresh tokens rotate, so the new one is stored."""
        if self.is_paused(link):
            raise api_error(409, "portal_link_paused", "portal access is paused after a new-device login")
        cached = self._access.get(link.id)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        if not link.refresh_token_enc:
            raise api_error(409, "no_portal_link", "the portal link has no token")
        try:
            tok = await self.client.refresh(self.cipher.decrypt(link.refresh_token_enc))
        except PortalError as exc:
            if exc.status in (400, 401):
                await self._mark(link.id, "revoked")
                raise api_error(409, "no_portal_link", "the portal link was revoked; link again") from exc
            raise
        async with self.repo.sessions() as s:
            row = await s.get(PortalLink, link.id)
            if tok.get("refresh_token"):
                row.refresh_token_enc = self.cipher.encrypt(tok["refresh_token"])
            await s.commit()
        self._remember_access(link.id, tok)
        return tok["access_token"]

    async def _mark(self, link_id: str, status: str) -> None:
        async with self.repo.sessions() as s:
            row = await s.get(PortalLink, link_id)
            if row is not None:
                row.status = status
                if status == "revoked":
                    row.revoked_at = utcnow()
                await s.commit()
        self._access.pop(link_id, None)

    async def revoke(self, link: PortalLink, user_id: str | None) -> None:
        if link.refresh_token_enc:
            try:
                await self.client.revoke(self.cipher.decrypt(link.refresh_token_enc))
            except Exception:  # noqa: BLE001 - revoke locally regardless
                log.warning("portal revoke call failed for link %s", link.id)
        await self._mark(link.id, "revoked")
        async with self.repo.sessions() as s:
            row = await s.get(PortalLink, link.id)
            row.refresh_token_enc = None
            await s.commit()
        await self.repo.append_subject("client", link.client_id, "portal_unlinked", "citizen", {"link": link.id},
                                       actor_user_id=user_id)

    async def pause_for_user(self, user_id: str, hours: int) -> int:
        """New-device login: pause every active link of the user's own clients (SIM-swap protection)."""
        until = utcnow() + timedelta(hours=hours)
        async with self.repo.sessions() as s:
            client_ids = [c for (c,) in (await s.execute(select(Client.id).where(Client.owner_user_id == user_id)))]
            rows = (await s.execute(select(PortalLink).where(PortalLink.client_id.in_(client_ids),
                                                             PortalLink.status == "active"))).scalars().all() \
                if client_ids else []
            for r in rows:
                r.paused_until = until
                self._access.pop(r.id, None)
            await s.commit()
        return len(rows)
