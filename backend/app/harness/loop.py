"""Every agent step runs inside this harness: act -> observe -> verify, with
L1 retry/repair (up to N), L2 escalation to the Supervisor, L3 hand-off to a human."""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Generic, TypeVar

from app.events import bus
from app.telemetry.latency import latency

log = logging.getLogger(__name__)
T = TypeVar("T")


class Level(StrEnum):
    COMMIT = "commit"
    L2_ESCALATE = "escalate"
    L3_HUMAN = "human"


@dataclass
class Verdict:
    ok: bool
    reason: str = ""
    confidence: float = 1.0
    needs_human: bool = False  # e.g. OTP, affidavit, out-of-policy: never retried


@dataclass
class StepOutcome(Generic[T]):
    level: Level
    value: T | None
    attempts: int
    reasons: list[str] = field(default_factory=list)


async def run_step(
    name: str,
    case_id: str,
    act: Callable[[int, list[str]], Awaitable[T]],
    verify: Callable[[T], Awaitable[Verdict] | Verdict],
    max_retries: int = 3,
    min_confidence: float = 0.6,
) -> StepOutcome[T]:
    """`act(attempt, prior_failure_reasons)` lets the agent repair using feedback from failed attempts."""
    reasons: list[str] = []
    value: T | None = None
    for attempt in range(1, max_retries + 1):
        bus.publish(case_id, "tool_call", {"name": name, "attempt": attempt, "status": "running"})
        try:
            with latency.span(f"tool.{name}", case=case_id, attempt=attempt):
                value = await act(attempt, reasons)
            v = verify(value)
            verdict = await v if hasattr(v, "__await__") else v  # type: ignore[misc]
        except Exception as exc:  # noqa: BLE001 - harness must contain agent failures
            log.warning("step %s attempt %d failed: %s", name, attempt, exc)
            verdict = Verdict(False, f"{type(exc).__name__}: {exc}")
        if verdict.needs_human:
            reasons.append(verdict.reason)
            bus.publish(case_id, "tool_call", {"name": name, "attempt": attempt, "status": "human",
                                               "reason": verdict.reason})
            return StepOutcome(Level.L3_HUMAN, value, attempt, reasons)
        if verdict.ok and verdict.confidence >= min_confidence:
            bus.publish(case_id, "tool_call", {"name": name, "attempt": attempt, "status": "done",
                                               "reason": verdict.reason})
            return StepOutcome(Level.COMMIT, value, attempt, reasons)
        reasons.append(verdict.reason or f"low confidence {verdict.confidence:.2f}")
        bus.publish(case_id, "tool_call", {"name": name, "attempt": attempt, "status": "retry",
                                           "reason": reasons[-1]})
    bus.publish(case_id, "tool_call", {"name": name, "attempt": max_retries, "status": "escalated",
                                       "reason": reasons[-1] if reasons else ""})
    return StepOutcome(Level.L2_ESCALATE, value, max_retries, reasons)


def as_dict(outcome: StepOutcome[Any]) -> dict[str, Any]:
    return {"level": outcome.level.value, "attempts": outcome.attempts, "reasons": outcome.reasons}
