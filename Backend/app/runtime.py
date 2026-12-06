"""Process runtime state that can change without a redeploy.

The budget kill switch: VAKRITI_KILL_SWITCH=true (a new revision, Backend/infra/kill_switch.sh) or a budget alert
pushed to POST /tasks/budget-alert (this process only, until a platform admin lifts it or the process restarts).
While it is on, live voice (WS /ws/voice, WS /ws/ivr) is refused and the apps fall back to chat."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.store.models import utcnow


@dataclass
class RuntimeState:
    kill_switch: bool = False
    kill_reason: str | None = None
    kill_since: datetime | None = None
    last_budget_alert: dict[str, Any] = field(default_factory=dict)

    def set_kill_switch(self, on: bool, reason: str | None = None) -> None:
        self.kill_switch = on
        self.kill_reason = reason if on else None
        self.kill_since = utcnow() if on else None

    def public(self) -> dict[str, Any]:
        return {"kill_switch": kill_switch_active(), "runtime_kill_switch": self.kill_switch,
                "reason": self.kill_reason, "since": self.kill_since.isoformat() if self.kill_since else None,
                "last_budget_alert": self.last_budget_alert or None}


state = RuntimeState()


def kill_switch_active() -> bool:
    from app.config import get_settings

    return bool(get_settings().kill_switch or state.kill_switch)
