"""In-process pub/sub that streams case events to Operator Console websockets."""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from typing import Any

from app.security.masking import mask_payload


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def subscribe(self, topic: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)
        self._subs[topic].add(q)
        return q

    def unsubscribe(self, topic: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subs[topic].discard(q)

    def publish(self, topic: str, type_: str, data: dict[str, Any]) -> None:
        msg = {"type": type_, "topic": topic, "ts": time.time(), "data": mask_payload(data)}
        for t in (topic, "*"):
            for q in list(self._subs.get(t, ())):
                if q.full():
                    q.get_nowait()  # drop oldest rather than block the voice loop
                q.put_nowait(msg)


bus = EventBus()
