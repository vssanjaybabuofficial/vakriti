"""Guardian safety gate: every write passes policy check -> spoken read-back -> undo window -> audit.

Actions are registered with `register(action, committer, policy, undo_seconds)`. A policy may raise
PolicyViolation (blocks the write) or return a `left_for_citizen` list (items that do not block a draft but
are shown to the citizen). Proposals are persisted in the `proposals` table with compare-and-set state
changes, so a double confirm or an undo racing the commit is safe, and `sweep()` re-runs commits that were
due while the server was down."""
from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import select, update

from app.events import bus
from app.guardian.readback import build_readback
from app.store.models import utcnow
from app.store.repo import Repo

log = logging.getLogger(__name__)
Committer = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
Policy = Callable[[Any, dict[str, Any]], Awaitable[list[str] | None]]  # (case, changes) -> left_for_citizen


class PolicyViolation(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ProposalState(StrEnum):
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    UNDO_WINDOW = "undo_window"
    COMMITTED = "committed"
    UNDONE = "undone"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    FAILED = "failed"  # the commit-time policy re-check or the committer failed


@dataclass
class Proposal:
    id: str
    case_id: str
    action: str
    changes: dict[str, Any]
    readback: str
    state: ProposalState = ProposalState.AWAITING_CONFIRMATION
    result: dict[str, Any] | None = None
    audience: str = "operator"  # who must confirm: citizen | operator | officer
    left_for_citizen: list[str] = field(default_factory=list)
    due_at: datetime | None = None
    created_by: str | None = None
    _task: asyncio.Task[None] | None = field(default=None, repr=False)
    _done: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "case_id": self.case_id, "action": self.action, "changes": self.changes,
                "readback": self.readback, "state": self.state.value, "audience": self.audience,
                "left_for_citizen": self.left_for_citizen}


@dataclass
class _Action:
    committer: Committer
    policy: Policy | None = None
    undo_seconds: float | None = None


class Guardian:
    def __init__(self, repo: Repo, undo_seconds: float = 15.0, persist: bool = True):
        self.repo = repo
        self.undo_seconds = undo_seconds
        self.persist = persist  # proposals table (compare-and-set); False = in-memory only
        self._proposals: dict[str, Proposal] = {}
        self._actions: dict[str, _Action] = {}

    @property
    def _committers(self) -> dict[str, Committer]:  # prototype name, kept for callers that read it
        return {k: a.committer for k, a in self._actions.items()}

    def register(self, action: str, committer: Committer, policy: Policy | None = None,
                 undo_seconds: float | None = None) -> None:
        self._actions[action] = _Action(committer, policy, undo_seconds)

    def undo_seconds_for(self, action: str) -> float:
        a = self._actions.get(action)
        return a.undo_seconds if a is not None and a.undo_seconds is not None else self.undo_seconds

    async def policy_check(self, case_id: str, action: str, changes: dict[str, Any]) -> list[str]:
        """Raise PolicyViolation to block; return the `left_for_citizen` list (non-blocking items)."""
        case = await self.repo.get_case(case_id)
        if case is None:
            raise PolicyViolation("no_case", f"case {case_id} not found")
        if action not in self._actions:
            raise PolicyViolation("unknown_action", f"action {action!r} is not allowed")
        registered = self._actions[action].policy
        if registered is not None:
            return list(await registered(case, changes) or [])
        if action == "submit_application":
            if case.status == "on_hold_review":
                raise PolicyViolation("on_hold", "the case is on hold for a manual check")
            if case.client_id is not None:
                from app.config import get_settings

                if get_settings().portal_mode != "final_submit":  # 2.0: the agent only ever saves drafts
                    raise PolicyViolation("draft_only", "the agent saves drafts only; the citizen submits")
            if case.consent_at is None:
                raise PolicyViolation("no_consent", "citizen consent (DPDP) has not been recorded")
            decision = case.decision or {}
            if decision.get("outcome") != "eligible" and not case.facts.get("override_approved"):
                raise PolicyViolation("not_eligible", "eligibility rules have not passed")
            unverified = [k for k, d in (case.documents or {}).items() if d.get("status") != "verified"]
            if unverified:
                raise PolicyViolation("docs_unverified", f"documents not verified: {', '.join(unverified)}")
            if decision.get("missing_documents"):
                still_missing = [d for d in decision["missing_documents"] if d not in (case.documents or {})]
                if still_missing:
                    raise PolicyViolation("docs_missing", f"missing documents: {', '.join(still_missing)}")
        if action == "update_facts":
            amount = changes.get("claim_amount")
            if amount is not None and float(amount) <= 0:
                raise PolicyViolation("bad_amount", "claim amount must be positive")
        return []

    # ------------------------------------------------------------------ persistence (compare-and-set)
    async def _save(self, prop: Proposal) -> None:
        if not self.persist:
            return
        from app.store.entities import ProposalRow

        async with self.repo.sessions() as s:
            s.add(ProposalRow(id=prop.id, case_id=prop.case_id, action=prop.action, changes=prop.changes,
                              readback=prop.readback, state=prop.state.value, audience=prop.audience,
                              left_for_citizen=prop.left_for_citizen, created_by=prop.created_by))
            await s.commit()

    async def _cas(self, prop: Proposal, expected: ProposalState, new: ProposalState, **values: Any) -> None:
        """Move expected -> new in the DB only if nobody else moved it first; otherwise PolicyViolation."""
        if self.persist:
            from app.store.entities import ProposalRow

            async with self.repo.sessions() as s:
                res = await s.execute(update(ProposalRow).where(ProposalRow.id == prop.id,
                                                                ProposalRow.state == expected.value)
                                      .values(state=new.value, version=ProposalRow.version + 1,
                                              updated_at=utcnow(), **values))
                await s.commit()
            if res.rowcount != 1:
                raise PolicyViolation("bad_state", f"proposal {prop.id} was already {expected.value}->changed")
        prop.state = new

    @staticmethod
    def _from_row(row: Any) -> Proposal:
        due = row.due_at
        if due is not None and due.tzinfo is None:
            due = due.replace(tzinfo=utcnow().tzinfo)
        return Proposal(row.id, row.case_id, row.action, dict(row.changes or {}), row.readback,
                        ProposalState(row.state), row.result, row.audience, list(row.left_for_citizen or []),
                        due, row.created_by)

    async def fetch(self, proposal_id: str) -> Proposal:
        """From memory, else from the proposals table (e.g. after a restart or on another instance)."""
        prop = self._proposals.get(proposal_id)
        if prop is not None:
            return prop
        if self.persist:
            from app.store.entities import ProposalRow

            async with self.repo.sessions() as s:
                row = await s.get(ProposalRow, proposal_id)
            if row is not None:
                prop = self._from_row(row)
                if prop.state in {ProposalState.COMMITTED, ProposalState.UNDONE, ProposalState.REJECTED,
                                  ProposalState.SUPERSEDED, ProposalState.FAILED}:
                    prop._done.set()
                self._proposals[prop.id] = prop
                return prop
        raise KeyError(proposal_id)

    async def sweep(self) -> int:
        """Restart sweeper: commit proposals whose undo window ended while the server was down, and re-arm
        the timers of those still inside their window. Returns how many were handled."""
        if not self.persist:
            return 0
        from app.store.entities import ProposalRow

        async with self.repo.sessions() as s:
            rows = (await s.execute(select(ProposalRow).where(
                ProposalRow.state == ProposalState.UNDO_WINDOW.value))).scalars().all()
        n = 0
        for row in rows:
            if row.id in self._proposals and self._proposals[row.id]._task is not None:
                continue
            if row.action not in self._actions:
                log.warning("sweeper: no committer registered for %s (proposal %s)", row.action, row.id)
                continue
            prop = self._from_row(row)
            self._proposals[prop.id] = prop
            delay = max(0.0, (prop.due_at - utcnow()).total_seconds()) if prop.due_at else 0.0
            prop._task = asyncio.create_task(self._commit_after_window(prop, delay))
            n += 1
        return n

    # ------------------------------------------------------------------ flow
    async def propose(self, case_id: str, action: str, changes: dict[str, Any], language: str = "ta",
                      readback_fields: dict[str, Any] | None = None, *, audience: str = "operator",
                      created_by: str | None = None, labels: dict[str, dict[str, str]] | None = None) -> Proposal:
        left = await self.policy_check(case_id, action, changes)
        # Supersede any earlier unconfirmed proposal for the same case/action.
        for p in list(self._proposals.values()):
            if p.case_id == case_id and p.action == action and p.state == ProposalState.AWAITING_CONFIRMATION:
                try:
                    await self._cas(p, ProposalState.AWAITING_CONFIRMATION, ProposalState.SUPERSEDED)
                except PolicyViolation:
                    pass
                p._done.set()
        if self.persist:
            await self._supersede_persisted(case_id, action)
        prop = Proposal(f"G{secrets.token_hex(6)}", case_id, action, dict(changes),
                        build_readback(readback_fields if readback_fields is not None else changes, language, labels),
                        audience=audience, left_for_citizen=left, created_by=created_by)
        self._proposals[prop.id] = prop
        await self._save(prop)
        await self.repo.append(case_id, "readback_proposed", "agent:guardian", prop.public())
        bus.publish(case_id, "readback", prop.public())
        return prop

    async def _supersede_persisted(self, case_id: str, action: str) -> None:
        from app.store.entities import ProposalRow

        async with self.repo.sessions() as s:
            await s.execute(update(ProposalRow).where(
                ProposalRow.case_id == case_id, ProposalRow.action == action,
                ProposalRow.state == ProposalState.AWAITING_CONFIRMATION.value)
                .values(state=ProposalState.SUPERSEDED.value, version=ProposalRow.version + 1))
            await s.commit()

    async def confirm(self, proposal_id: str, confirmed: bool, corrections: dict[str, Any] | None = None,
                      language: str = "ta", actor: str = "citizen", labels: dict[str, dict[str, str]] | None = None
                      ) -> Proposal:
        prop = await self._get(proposal_id, ProposalState.AWAITING_CONFIRMATION)
        if corrections:
            # "Illa, 1,25,000": re-propose with the correction, reading back ONLY the changed fields.
            await self._cas(prop, ProposalState.AWAITING_CONFIRMATION, ProposalState.SUPERSEDED)
            prop._done.set()
            await self.repo.append(prop.case_id, "readback_corrected", actor, {"proposal": prop.id, **corrections})
            merged = {**prop.changes, **corrections}
            return await self.propose(prop.case_id, prop.action, merged, language, readback_fields=corrections,
                                      audience=prop.audience, created_by=prop.created_by, labels=labels)
        if not confirmed:
            await self._cas(prop, ProposalState.AWAITING_CONFIRMATION, ProposalState.REJECTED)
            prop._done.set()
            await self.repo.append(prop.case_id, "readback_rejected", actor, {"proposal": prop.id})
            bus.publish(prop.case_id, "proposal_state", prop.public())
            return prop
        seconds = self.undo_seconds_for(prop.action)
        due = utcnow() + timedelta(seconds=seconds)
        await self._cas(prop, ProposalState.AWAITING_CONFIRMATION, ProposalState.UNDO_WINDOW, due_at=due)
        prop.due_at = due
        await self.repo.append(prop.case_id, "readback_confirmed", actor, {"proposal": prop.id})
        bus.publish(prop.case_id, "undo_window", {**prop.public(), "seconds": seconds})
        prop._task = asyncio.create_task(self._commit_after_window(prop, seconds))
        return prop

    async def undo(self, proposal_id: str, actor: str = "operator") -> Proposal:
        prop = await self._get(proposal_id, ProposalState.UNDO_WINDOW)
        await self._cas(prop, ProposalState.UNDO_WINDOW, ProposalState.UNDONE)
        if prop._task:
            prop._task.cancel()
        prop._done.set()
        await self.repo.append(prop.case_id, "write_undone", actor, {"proposal": prop.id})
        bus.publish(prop.case_id, "proposal_state", prop.public())
        return prop

    async def commit_now(self, proposal_id: str) -> Proposal:
        """Skip the remaining undo window (operator 'commit now' button / tests)."""
        prop = await self._get(proposal_id, ProposalState.UNDO_WINDOW)
        if prop._task:
            prop._task.cancel()
        await self._commit(prop)
        return prop

    async def wait(self, proposal_id: str) -> Proposal:
        prop = self._proposals[proposal_id]
        await prop._done.wait()
        return prop

    def get(self, proposal_id: str) -> Proposal:
        return self._proposals[proposal_id]

    async def _get(self, proposal_id: str, state: ProposalState) -> Proposal:
        prop = await self.fetch(proposal_id)
        if prop.state != state:
            raise PolicyViolation("bad_state", f"proposal {proposal_id} is {prop.state.value}, expected {state.value}")
        return prop

    async def _commit_after_window(self, prop: Proposal, seconds: float | None = None) -> None:
        try:
            await asyncio.sleep(self.undo_seconds if seconds is None else seconds)
        except asyncio.CancelledError:
            return
        try:
            await self._commit(prop)
        except PolicyViolation as pv:
            log.info("proposal %s not committed: %s", prop.id, pv)
            await self._settle_from_db(prop)
        except Exception:
            log.exception("commit of proposal %s failed", prop.id)

    async def _settle_from_db(self, prop: Proposal, wait_result: float = 5.0) -> None:
        """Another instance (or a timer from before a restart) moved the proposal first: take its final state from
        the database so local waiters are released instead of waiting forever."""
        if not self.persist or prop._done.is_set():
            return
        from app.store.entities import ProposalRow

        terminal = {ProposalState.COMMITTED, ProposalState.UNDONE, ProposalState.REJECTED, ProposalState.SUPERSEDED,
                    ProposalState.FAILED}
        deadline = asyncio.get_running_loop().time() + wait_result
        while True:
            async with self.repo.sessions() as s:
                row = await s.get(ProposalRow, prop.id)
            if row is None or ProposalState(row.state) not in terminal:
                return
            # a commit claimed elsewhere stores its result right after the committer returns
            if row.state != ProposalState.COMMITTED.value or row.result is not None \
                    or asyncio.get_running_loop().time() >= deadline:
                prop.state, prop.result = ProposalState(row.state), row.result
                prop.left_for_citizen = list(row.left_for_citizen or [])
                prop._done.set()
                return
            await asyncio.sleep(0.05)

    async def _commit(self, prop: Proposal) -> None:
        try:
            left = await self.policy_check(prop.case_id, prop.action, prop.changes)  # state may have changed
        except PolicyViolation as pv:
            await self._fail(prop, {"code": pv.code, "message": str(pv)})
            raise
        # Claim the commit first: an undo racing this point now fails its compare-and-set.
        await self._cas(prop, ProposalState.UNDO_WINDOW, ProposalState.COMMITTED, left_for_citizen=left)
        prop.left_for_citizen = left
        try:
            prop.result = await self._actions[prop.action].committer(prop.case_id, prop.changes)
        except Exception as exc:
            prop.result = {"error": str(exc)}
            await self._store_result(prop)
            prop._done.set()
            await self.repo.append(prop.case_id, "write_failed", "agent:guardian",
                                   {"proposal": prop.id, "action": prop.action, "error": str(exc)})
            raise
        await self._store_result(prop)
        prop._done.set()
        await self.repo.append(prop.case_id, "write_committed", "agent:guardian",
                               {"proposal": prop.id, "action": prop.action, "changes": prop.changes,
                                "result": prop.result})
        bus.publish(prop.case_id, "proposal_state", prop.public())

    async def _store_result(self, prop: Proposal) -> None:
        if not self.persist:
            return
        from app.store.entities import ProposalRow

        async with self.repo.sessions() as s:
            await s.execute(update(ProposalRow).where(ProposalRow.id == prop.id)
                            .values(result=_jsonable(prop.result), updated_at=utcnow()))
            await s.commit()

    async def _fail(self, prop: Proposal, result: dict[str, Any]) -> None:
        try:
            await self._cas(prop, prop.state, ProposalState.FAILED, result=result)
        except PolicyViolation:
            return
        prop.result = result
        prop._done.set()
        await self.repo.append(prop.case_id, "write_blocked", "agent:guardian",
                               {"proposal": prop.id, "action": prop.action, **result})
        bus.publish(prop.case_id, "proposal_state", prop.public())


def _jsonable(value: Any) -> Any:
    import json

    return json.loads(json.dumps(value, default=str))
