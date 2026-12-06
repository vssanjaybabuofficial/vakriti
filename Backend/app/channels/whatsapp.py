"""WhatsApp Business (Meta Cloud API). Without credentials, messages go to the console's simulated pane."""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import get_settings
from app.events import bus
from app.security.secrets import secrets

log = logging.getLogger(__name__)
GRAPH = "https://graph.facebook.com/v21.0"


class WhatsApp:
    def __init__(self) -> None:
        self.s = get_settings()
        # Credentials come from Secret Manager (whatsapp-token / whatsapp-phone-id); empty -> simulated pane.
        self._token = secrets().get("whatsapp_token")
        self._phone_id = secrets().get("whatsapp_phone_id")
        # Simulated inbound media (no Meta credentials): media id -> (bytes, mime). Filled by the local simulator
        # and tests; never consulted when the Cloud API is configured.
        self.simulated_media: dict[str, tuple[bytes, str]] = {}

    @property
    def live(self) -> bool:
        return bool(self._token and self._phone_id)

    async def send_text(self, case_id: str, to: str | None, body: str) -> dict[str, Any]:
        bus.publish(case_id, "whatsapp_out", {"to": to, "body": body, "live": self.live})
        if not self.live or not to:
            return {"simulated": True}
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.post(
                f"{GRAPH}/{self._phone_id}/messages",
                headers={"Authorization": f"Bearer {self._token}"},
                json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": body}},
            )
            if r.status_code >= 400:
                log.warning("whatsapp send failed: %s %s", r.status_code, r.text[:200])
            return r.json()

    async def download_media(self, media_id: str) -> tuple[bytes, str]:
        if not self.live:
            if media_id in self.simulated_media:
                return self.simulated_media[media_id]
            raise LookupError(f"media {media_id} is not available (WhatsApp is simulated)")
        async with httpx.AsyncClient(timeout=20) as http:
            headers = {"Authorization": f"Bearer {self._token}"}
            meta = (await http.get(f"{GRAPH}/{media_id}", headers=headers)).json()
            blob = await http.get(meta["url"], headers=headers)
            return blob.content, meta.get("mime_type", "image/jpeg")

    async def send_template(self, topic: str, to: str | None, template: str, params: list[str],
                            language: str = "en") -> dict[str, Any]:
        """Template message: required for updates outside the 24-hour customer-service window."""
        bus.publish(topic, "whatsapp_out", {"to": to, "template": template, "params": params, "live": self.live})
        if not self.live or not to:
            return {"simulated": True}
        lang = {"en": "en", "ta": "ta", "hi": "hi"}.get(language, "en")
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.post(
                f"{GRAPH}/{self._phone_id}/messages",
                headers={"Authorization": f"Bearer {self._token}"},
                json={"messaging_product": "whatsapp", "to": to, "type": "template",
                      "template": {"name": template, "language": {"code": lang}, "components": [
                          {"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}]}},
            )
            if r.status_code >= 400:
                log.warning("whatsapp template send failed: %s %s", r.status_code, r.text[:200])
            return r.json()


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """Meta webhook X-Hub-Signature-256: sha256=<hex HMAC-SHA256 of the raw body with the app secret>."""
    import hashlib
    import hmac

    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))
