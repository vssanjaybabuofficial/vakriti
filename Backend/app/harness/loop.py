"""Agent harness. Every agent step runs inside `run_step` under the CHARIOT contract (app/harness/chariot.py):

    authority check -> [act -> observe -> verify]* -> commit | fallback | escalate | human
    with context digest, per-attempt rationale, backoff, outcome accounting and a persisted trace.

Levels: COMMIT (verified), L2_ESCALATE (retry budget spent -> Supervisor), L3_HUMAN (OTP, retake, out of
policy: never retried), DENIED (agent lacked authority; nothing ran).

`run_loop` is the outer, goal-directed loop (observe -> decide -> act until done) with an iteration budget,
a deadline and no-progress detection, so no agent can spin forever.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Generic, TypeVar

from app.events import bus
from app.harness.chariot import Attempt, AuthorityDenied, StepTrace, check_authority, ledger
from app.harness.context import ContextPack
from app.telemetry.latency import latency

log = logging.getLogger(__name__)
T = TypeVar("T")
S = TypeVar("S")


class Level(StrEnum):
    COMMIT = "commit"
    L2_ESCALATE = "escalate"
    L3_HUMAN = "human"
    DENIED = "denied"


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
    degraded: bool = False  # True when the value came from the fallback, not a verified attempt
    trace: StepTrace | None = None


# ---------------------------------------------------------------- runtime binding
class _Runtime:
    repo: Any = None
    memory: Any = None
    backoff: float = 0.2


runtime = _Runtime()


def bind(repo: Any, memory: Any, backoff: float = 0.2) -> None:
    """Give the harness somewhere to persist traces (audit log) and episodes (memory)."""
    runtime.repo, runtime.memory, runtime.backoff = repo, memory, backoff


async def _persist(trace: StepTrace, outcome: StepOutcome[Any]) -> None:
    # A fallback result is a commit for the caller but a failure for learning: record it as "degraded"
    # so it shows up in the agent's lessons and in the outcome ledger.
    label = "degraded" if outcome.degraded else trace.level
    ledger.record(trace.agent, trace.action, label, outcome.attempts)
    summary = (f"ok after {outcome.attempts} attempt(s): {trace.rationale}" if label == Level.COMMIT
               else f"{label}: {trace.rationale}")
    try:
        if runtime.memory is not None:
            await runtime.memory.record_episode(trace.agent, trace.action, label, summary,
                                                case_id=trace.case_id, trace_id=trace.trace_id,
                                                detail={"attempts": outcome.attempts, "degraded": outcome.degraded})
        if runtime.repo is not None and await runtime.repo.get_case(trace.case_id) is not None:
            await runtime.repo.append(trace.case_id, "harness_step", trace.agent, trace.to_dict())
    except Exception:
        log.exception("could not persist trace for %s/%s", trace.agent, trace.action)


def _publish(trace: StepTrace, status: str, reason: str, attempt: int) -> None:
    bus.publish(trace.case_id, "tool_call", {"name": trace.action, "agent": trace.agent, "attempt": attempt,
                                             "status": status, "reason": reason, "trace_id": trace.trace_id})


async def run_step(
    name: str,
    case_id: str,
    act: Callable[[int, list[str]], Awaitable[T]],
    verify: Callable[[T], Awaitable[Verdict] | Verdict],
    max_retries: int = 3,
    min_confidence: float = 0.6,
    *,
    agent: str | None = None,
    context: ContextPack | None = None,
    fallback: Callable[[list[str]], Awaitable[T]] | None = None,
    via_guardian: bool = False,
) -> StepOutcome[T]:
    """`act(attempt, prior_failure_reasons)` lets the agent repair using feedback from failed attempts."""
    trace, token = StepTrace.start(agent or "internal", name, case_id)
    reasons: list[str] = []
    value: T | None = None
    outcome: StepOutcome[T] | None = None
    try:
        # A: authority (default deny for named agents; unnamed internal steps are marked as such)
        if agent is not None:
            try:
                trace.authority = check_authority(agent, name, via_guardian)
            except AuthorityDenied as denied:
                reasons.append(str(denied))
                _publish(trace, "denied", str(denied), 0)
                outcome = StepOutcome(Level.DENIED, None, 0, reasons, trace=trace)
                return outcome
        else:
            trace.authority = "internal (unscoped)"
        # C: context the model was shown
        if context is not None:
            trace.context_digest, trace.context_keys = context.digest(), context.keys()

        for attempt in range(1, max_retries + 1):
            _publish(trace, "running", "", attempt)
            t0 = time.perf_counter()
            error: str | None = None
            try:
                with latency.span(f"tool.{name}", case=case_id, attempt=attempt, trace=trace.trace_id):
                    value = await act(attempt, reasons)
                v = verify(value)
                verdict = await v if hasattr(v, "__await__") else v  # type: ignore[misc]
            except Exception as exc:  # noqa: BLE001 - harness must contain agent failures
                log.warning("step %s attempt %d failed: %s", name, attempt, exc)
                error = f"{type(exc).__name__}: {exc}"
                verdict = Verdict(False, error, 0.0)
            ms = round((time.perf_counter() - t0) * 1000, 1)

            # H: honesty — a passing verdict below the confidence bar is a guess, not a result
            reason = verdict.reason
            if verdict.ok and verdict.confidence < min_confidence:
                reason = f"low confidence {verdict.confidence:.2f} < {min_confidence:.2f}: not committing a guess"
            trace.attempts.append(Attempt(attempt, verdict.ok and verdict.confidence >= min_confidence,
                                          reason, verdict.confidence, ms, error))  # I: per-attempt rationale

            if verdict.needs_human:
                reasons.append(reason)
                _publish(trace, "human", reason, attempt)
                outcome = StepOutcome(Level.L3_HUMAN, value, attempt, reasons, trace=trace)
                return outcome
            if verdict.ok and verdict.confidence >= min_confidence:
                _publish(trace, "done", reason, attempt)
                outcome = StepOutcome(Level.COMMIT, value, attempt, reasons, trace=trace)
                return outcome
            reasons.append(reason or "verification failed")
            _publish(trace, "retry", reasons[-1], attempt)
            # R: back off only on exceptions (likely transient); a failed verification retries at once with feedback
            if error is not None and attempt < max_retries and runtime.backoff > 0:
                delay = runtime.backoff * 2 ** (attempt - 1)
                trace.recovery.append(f"backoff {delay:.2f}s after {error.split(':')[0]}")
                await asyncio.sleep(delay)

        # R: budget spent -> degrade gracefully if a fallback exists, else escalate
        if fallback is not None:
            try:
                value = await fallback(reasons)
                trace.recovery.append("fallback used")
                _publish(trace, "done", "fallback (degraded)", max_retries)
                outcome = StepOutcome(Level.COMMIT, value, max_retries, reasons, degraded=True, trace=trace)
                return outcome
            except Exception as exc:  # noqa: BLE001
                reasons.append(f"fallback failed: {type(exc).__name__}: {exc}")
        trace.recovery.append("escalated to supervisor")
        _publish(trace, "escalated", reasons[-1] if reasons else "", max_retries)
        outcome = StepOutcome(Level.L2_ESCALATE, value, max_retries, reasons, trace=trace)
        return outcome
    finally:
        if outcome is None:  # cancelled mid-step
            outcome = StepOutcome(Level.L2_ESCALATE, value, len(trace.attempts), reasons + ["cancelled"], trace=trace)
        # O + I: exactly one level and one human-readable rationale per step
        if outcome.level == Level.COMMIT and trace.attempts and not outcome.degraded:
            rationale = trace.attempts[-1].reason
        else:
            rationale = "; ".join(outcome.reasons[-2:]) or outcome.level.value
        trace.finish(token, outcome.level.value, rationale)
        await _persist(trace, outcome)  # T: audit + episodic memory


def as_dict(outcome: StepOutcome[Any]) -> dict[str, Any]:
    d: dict[str, Any] = {"level": outcome.level.value, "attempts": outcome.attempts, "reasons": outcome.reasons}
    if outcome.degraded:
        d["degraded"] = True
    if outcome.trace is not None:
        d |= {"trace_id": outcome.trace.trace_id, "step_id": outcome.trace.step_id,
              "rationale": outcome.trace.rationale, "context_digest": outcome.trace.context_digest}
    return d


# ---------------------------------------------------------------- outer loop
@dataclass
class LoopResult:
    goal: str
    iterations: int
    stopped: str  # done | budget | deadline | no_progress | escalated | denied
    results: list[Any] = field(default_factory=list)
    trace_id: str = ""


async def run_loop(
    goal: str,
    case_id: str,
    *,
    agent: str,
    observe: Callable[[], Awaitable[S]],
    done: Callable[[S], bool],
    step: Callable[[S, int], Awaitable[Any]],
    max_iterations: int = 10,
    deadline_s: float | None = None,
    fingerprint: Callable[[S], Any] = repr,
    stop_on_escalation: bool = True,
) -> LoopResult:
    """observe -> (done?) -> step, bounded. Nested run_step calls share this loop's trace id."""
    trace, token = StepTrace.start(agent, goal, case_id)
    result = LoopResult(goal, 0, "budget", trace_id=trace.trace_id)
    start = time.monotonic()
    last_fp: Any = object()
    try:
        try:
            trace.authority = check_authority(agent, goal)
        except AuthorityDenied as denied:
            result.stopped = "denied"
            trace.recovery.append(str(denied))
            return result
        for i in range(1, max_iterations + 1):
            if deadline_s is not None and time.monotonic() - start > deadline_s:
                result.stopped = "deadline"
                break
            state = await observe()
            if done(state):
                result.stopped = "done"
                break
            fp = fingerprint(state)
            if fp == last_fp:  # the last step changed nothing: stop instead of spinning
                result.stopped = "no_progress"
                break
            last_fp = fp
            out = await step(state, i)
            result.iterations = i
            result.results.append(out)
            if stop_on_escalation and isinstance(out, StepOutcome) and out.level != Level.COMMIT:
                result.stopped = "escalated" if out.level != Level.DENIED else "denied"
                break
        return result
    finally:
        trace.finish(token, result.stopped, f"{result.iterations} iteration(s); stopped: {result.stopped}")
        ledger.record(agent, goal, result.stopped, result.iterations)
        if runtime.memory is not None:
            try:
                await runtime.memory.record_episode(agent, goal, "commit" if result.stopped == "done" else "escalate",
                                                    trace.rationale, case_id=case_id, trace_id=trace.trace_id)
            except Exception:
                log.exception("could not record loop episode")
