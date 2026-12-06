"""Status sync for 2.0 drafts (M10): the portal webhook first, polling `GET /api/v1/applications/{ref}` with the
delegated token as a fallback (no page scraping). Each change updates the case, writes a notification, sends a
WhatsApp template (simulated without a token) and an FCM push (simulated locally).

Grievances: when an officer/operator approves an escalation checkpoint, the drafted grievance is actually sent,
to the demo grievance inbox (vault `grievances/`), and audited."""
from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.assistant.i18n import status_word, t
from app.events import bus
from app.store.entities import PortalDraft, PortalLink
from app.store.models import utcnow

log = logging.getLogger(__name__)
TERMINAL = {"completed", "rejected"}
# Portal statuses only move forward (webhooks retry and can arrive out of order or be replayed).
# under_review <-> query_raised share a rank: a query and its answer move both ways.
RANK = {"draft": 0, "submitted": 1, "under_review": 2, "query_raised": 2, "approved": 3, "completed": 4,
        "rejected": 4}
CASE_STATUS = {"submitted": "submitted", "under_review": "under_review", "query_raised": "query_raised",
               "approved": "approved", "completed": "completed", "rejected": "rejected"}


def _backwards(prev: str | None, new: str) -> bool:
    """True when `prev -> new` would move a draft back (or out of a final status)."""
    if not prev or prev == new:
        return False
    if prev in TERMINAL:
        return True
    return RANK.get(new, 0) < RANK.get(prev, 0)


def verify_portal_signature(secret: str, body: bytes, header: str | None) -> bool:
    """X-Portal-Signature: sha256=<hex HMAC-SHA256 of the raw body with portal-webhook-secret>."""
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


class PortalSync:
    def __init__(self, repo: Any, links: Any, notifier: Any, registry: Any, settings: Any, vault: Any = None):
        self.repo, self.links, self.notifier, self.registry, self.s, self.vault = (repo, links, notifier, registry,
                                                                                    settings, vault)

    async def apply(self, draft_ref: str, status: str, arn: str | None = None, source: str = "webhook",
                    event: str | None = None) -> dict[str, Any]:
        async with self.repo.sessions() as s:
            draft = (await s.execute(select(PortalDraft).where(PortalDraft.draft_ref == draft_ref))).scalar()
            if draft is None:
                return {"draft_ref": draft_ref, "ignored": "unknown draft"}
            prev = draft.status
            if _backwards(prev, status):
                log.info("portal %s: ignored %s -> %s (%s, out of order or replayed)", draft_ref, prev, status, source)
                return {"draft_ref": draft_ref, "case_id": draft.case_id, "status": prev, "changed": False,
                        "ignored": "stale"}
            changed = status != prev or (arn and arn != draft.arn)
            draft.status, draft.state = status, status
            if arn:
                draft.arn = arn
            draft.synced_at = utcnow()
            await s.commit()
            case_id = draft.case_id
        if not changed:
            return {"draft_ref": draft_ref, "case_id": case_id, "status": status, "changed": False}
        case = await self.repo.get_case(case_id)
        fields: dict[str, Any] = {"portal_status": status}
        if status in CASE_STATUS:
            fields["status"] = CASE_STATUS[status]  # the portal is the source of truth after submission
        if arn:
            fields["arn"] = arn
        if status == "submitted" and case.submitted_at is None:
            fields["submitted_at"] = utcnow()
        fields["next_check_at"] = None if status in TERMINAL else utcnow() + timedelta(days=5)
        case = await self.repo.update_case(case_id, **fields)
        await self.repo.append(case_id, "portal_status", f"portal:{source}",
                               {"draft_ref": draft_ref, "prev": prev, "status": status, "arn": arn, "event": event})
        bus.publish(case_id, "case_card", {"id": case_id, "status": case.status, "arn": case.arn})
        await self._notify(case, status, arn or case.arn)
        return {"draft_ref": draft_ref, "case_id": case_id, "status": status, "changed": True}

    async def _notify(self, case: Any, status: str, arn: str | None) -> None:
        if self.notifier is None:
            return
        lang = case.language if case.language in {"en", "ta", "hi"} else "en"
        try:
            name = self.registry.get(case.scheme, case.scheme_version).name(lang) if case.scheme else ""
        except KeyError:
            name = case.scheme or ""
        body = t("status_update", lang, scheme=name, arn=f" ({arn})" if arn else "", status=status_word(status, lang))
        template = self.s.whatsapp_template_query if status == "query_raised" else self.s.whatsapp_template_status
        await self.notifier.notify_case(case, f"status_{status}", "Application update", body,
                                        data={"status": status, "arn": arn or ""},
                                        whatsapp_template=template,
                                        whatsapp_params=[name, arn or "-", status_word(status, lang)])

    async def poll(self) -> list[dict[str, Any]]:
        """Fallback when a webhook was missed: ask the portal about every open draft."""
        async with self.repo.sessions() as s:
            drafts = (await s.execute(select(PortalDraft).where(PortalDraft.status.not_in(list(TERMINAL))))).scalars()
            drafts = list(drafts)
        results = []
        for d in drafts:
            async with self.repo.sessions() as s:
                link = await s.get(PortalLink, d.link_id) if d.link_id else None
            if link is None or link.status != "active" or self.links.is_paused(link):
                continue
            try:
                token = await self.links.access_token(link)
                app = await self.links.client.application(token, d.draft_ref)
            except Exception as exc:  # noqa: BLE001 - one draft failing must not stop the sweep
                log.warning("poll %s failed: %s", d.draft_ref, exc)
                results.append({"draft_ref": d.draft_ref, "error": str(exc)[:120]})
                continue
            results.append(await self.apply(d.draft_ref, app.get("status") or app.get("state") or d.status,
                                            app.get("arn"), source="poll"))
        return results

    async def send_grievance(self, case_id: str, text: str, approved_by: str | None) -> str:
        """Send an approved grievance to the demo grievance inbox (no real grievance system is contacted)."""
        key = f"grievances/{case_id}-{utcnow().strftime('%Y%m%dT%H%M%S')}.txt"
        uri = self.vault.put(key, text.encode(), "text/plain") if self.vault is not None else key
        await self.repo.append(case_id, "grievance_sent", "agent:tracking",
                               {"inbox": "demo-grievance-inbox", "chars": len(text)}, actor_user_id=approved_by)
        bus.publish(case_id, "tool_call", {"name": "send_grievance", "status": "done", "reason": "sent to demo inbox"})
        return uri
