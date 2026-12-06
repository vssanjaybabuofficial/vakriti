"""Process-wide handles to the Vakriti 2.0 services, bound in app.main's lifespan (and by tests).

Routers read `core.<service>`; nothing here creates network clients at import time."""
from __future__ import annotations

from typing import Any


class Core:
    repo: Any = None
    registry: Any = None
    guardian: Any = None
    supervisor: Any = None
    hitl: Any = None
    users: Any = None
    documents: Any = None
    drafts: Any = None
    worker: Any = None
    portal_links: Any = None
    notifier: Any = None
    checks: Any = None
    assistant: Any = None
    conversations: Any = None
    tracker: Any = None
    vault: Any = None
    whatsapp: Any = None
    router: Any = None  # ToolRouter
    memory: Any = None
    portal_sync: Any = None
    usage: Any = None
    abuse: Any = None  # AbuseSignals (layer-3 flags)
    imports: Any = None  # WhatsappImportService (M11)
    policies: Any = None  # PolicyService (M12)


core = Core()
