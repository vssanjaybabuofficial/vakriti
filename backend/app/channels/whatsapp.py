"""WhatsApp Business (Meta Cloud API). Without credentials, messages go to the console's simulated pane."""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import get_settings
from app.events import bus

log = logging.getLogger(__name__)
GRAPH = "https://graph.facebook.com/v21.0"


class WhatsApp:
    def __init__(self) -> None:
        self.s = get_settings()

    @property
    def live(self) -> bool:
        return bool(self.s.whatsapp_token and self.s.whatsapp_phone_id)

    async def send_text(self, case_id: str, to: str | None, body: str) -> dict[str, Any]:
        bus.publish(case_id, "whatsapp_out", {"to": to, "body": body, "live": self.live})
        if not self.live or not to:
            return {"simulated": True}
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.post(
                f"{GRAPH}/{self.s.whatsapp_phone_id}/messages",
                headers={"Authorization": f"Bearer {self.s.whatsapp_token}"},
                json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": body}},
            )
            if r.status_code >= 400:
                log.warning("whatsapp send failed: %s %s", r.status_code, r.text[:200])
            return r.json()

    async def download_media(self, media_id: str) -> tuple[bytes, str]:
        async with httpx.AsyncClient(timeout=20) as http:
            headers = {"Authorization": f"Bearer {self.s.whatsapp_token}"}
            meta = (await http.get(f"{GRAPH}/{media_id}", headers=headers)).json()
            blob = await http.get(meta["url"], headers=headers)
            return blob.content, meta.get("mime_type", "image/jpeg")
