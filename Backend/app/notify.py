"""Notifications (M10): one row per notice (in-app list), plus FCM push to registered devices and WhatsApp
templates. Without Firebase credentials / a WhatsApp token (local), push and WhatsApp are simulated: they are
published on the event bus (`push_out`, `whatsapp_out`) and logged, never sent."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import select

from app.config import Settings
from app.consents import has_consent
from app.events import bus
from app.store.entities import Device, Notification, User

log = logging.getLogger(__name__)


def public_notification(n: Notification) -> dict[str, Any]:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "data": n.data or {},
            "case_id": n.case_id, "client_id": n.client_id, "channels": n.channels or [],
            "created_at": n.created_at.isoformat() if n.created_at else None,
            "read_at": n.read_at.isoformat() if n.read_at else None, "read": n.read_at is not None}


class Notifier:
    def __init__(self, repo: Any, whatsapp: Any, settings: Settings) -> None:
        self.repo, self.whatsapp, self.s = repo, whatsapp, settings

    @property
    def push_live(self) -> bool:
        return self.s.auth_mode_resolved() == "firebase" and not self.s.is_local

    async def notify(self, user_id: str, kind: str, title: str, body: str, *, case_id: str | None = None,
                     client_id: str | None = None, data: dict[str, Any] | None = None, push: bool = True,
                     whatsapp_template: str | None = None, whatsapp_params: list[str] | None = None,
                     whatsapp_to: str | None = None, essential: bool = False) -> Notification:
        """`essential`: a security notice (new-device login) that is sent whatever the `notify` consent says;
        every other WhatsApp template to a citizen needs the client's `notify` consent (in-app always works)."""
        channels = ["in_app"]
        async with self.repo.sessions() as s:
            user = await s.get(User, user_id)
            devices = list((await s.execute(select(Device).where(Device.user_id == user_id))).scalars()) if push \
                else []
        if devices:
            channels.append("push")
        to = whatsapp_to or (user.phone if user else None)
        if whatsapp_template and to and not essential and user is not None and user.role == "citizen" \
                and not await has_consent(self.repo, client_id or user.self_client_id, "notify"):
            log.info("whatsapp %s not sent to %s: no notify consent", kind, user_id)
            to = None
        if whatsapp_template and to:
            channels.append("whatsapp")
        n = Notification(user_id=user_id, case_id=case_id, client_id=client_id, kind=kind, title=title, body=body,
                         data=data or {}, channels=channels)
        async with self.repo.sessions() as s:
            s.add(n)
            await s.commit()
        public = public_notification(n)
        bus.publish(f"user:{user_id}", "notification", public)
        if case_id:
            bus.publish(case_id, "notification", public)
        if devices:
            await self._push(devices, title, body, {"kind": kind, "case_id": case_id or "", **(data or {})}, case_id)
        if whatsapp_template and to:
            lang = user.language if user else "en"
            try:
                await self.whatsapp.send_template(case_id or f"user:{user_id}", to, whatsapp_template,
                                                  whatsapp_params or [body], lang)
            except Exception:
                log.exception("whatsapp template send failed")
        return n

    async def _push(self, devices: list[Device], title: str, body: str, data: dict[str, Any],
                    case_id: str | None) -> None:
        topic = case_id or "push"
        if not self.push_live:
            bus.publish(topic, "push_out", {"devices": len(devices), "title": title, "body": body, "simulated": True})
            log.info("push (simulated) to %d device(s): %s", len(devices), title)
            return
        try:  # pragma: no cover - needs Firebase credentials
            from firebase_admin import messaging

            from app.auth.firebase import firebase_app

            msg = messaging.MulticastMessage(tokens=[d.push_token for d in devices],
                                             notification=messaging.Notification(title=title, body=body),
                                             data={k: str(v) for k, v in data.items()})
            await asyncio.to_thread(messaging.send_each_for_multicast, msg, False, firebase_app())
        except Exception:
            log.exception("FCM push failed")

    async def notify_case(self, case: Any, kind: str, title: str, body: str, **kw: Any) -> list[Notification]:
        """Tell the people responsible for a case: the citizen owner, else the CSC's operators."""
        out = []
        if case.owner_user_id:
            out.append(await self.notify(case.owner_user_id, kind, title, body, case_id=case.id,
                                         client_id=case.client_id, **kw))
            return out
        async with self.repo.sessions() as s:
            ops = (await s.execute(select(User.id).where(User.role == "csc_operator",
                                                         User.csc_id == case.csc_id))).all()
        kw.pop("whatsapp_template", None)
        for (uid,) in ops:
            out.append(await self.notify(uid, kind, title, body, case_id=case.id, client_id=case.client_id, **kw))
        return out
