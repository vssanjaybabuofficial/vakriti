"""Guardian safety gate: every write passes policy check -> spoken read-back -> undo window -> audit."""
from __future__ import annotations

import asyncio
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.events import bus
from app.guardian.readback import build_readback
from app.store.repo import Repo

Committer = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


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


@dataclass
class Proposal:
    id: str
    case_id: str
    action: str
    changes: dict[str, Any]
    readback: str
    state: ProposalState = ProposalState.AWAITING_CONFIRMATION
    result: dict[str, Any] | None = None
    _task: asyncio.Task[None] | None = field(default=None, repr=False)
    _done: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "case_id": self.case_id, "action": self.action, "changes": self.changes,
                "readback": self.readback, "state": self.state.value}


class Guardian:
    def __init__(self, repo: Repo, undo_seconds: float = 15.0):
        self.repo = repo
        self.undo_seconds = undo_seconds
        self._proposals: dict[str, Proposal] = {}
        self._committers: dict[str, Committer] = {}

    def register(self, action: str, committer: Committer) -> None:
        self._committers[action] = committer

    async def policy_check(self, case_id: str, action: str, changes: dict[str, Any]) -> None:
        case = await self.repo.get_case(case_id)
        if case is None:
            raise PolicyViolation("no_case", f"case {case_id} not found")
        if action not in self._committers:
            raise PolicyViolation("unknown_action", f"action {action!r} is not allowed")
        if action == "submit_application":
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

    async def propose(self, case_id: str, action: str, changes: dict[str, Any], language: str = "ta",
                      readback_fields: dict[str, Any] | None = None) -> Proposal:
        await self.policy_check(case_id, action, changes)
        # Supersede any earlier unconfirmed proposal for the same case/action.
        for p in self._proposals.values():
            if p.case_id == case_id and p.action == action and p.state == ProposalState.AWAITING_CONFIRMATION:
                p.state = ProposalState.SUPERSEDED
                p._done.set()
        prop = Proposal(f"G{secrets.token_hex(3)}", case_id, action, dict(changes),
                        build_readback(readback_fields if readback_fields is not None else changes, language))
        self._proposals[prop.id] = prop
        await self.repo.append(case_id, "readback_proposed", "agent:guardian", prop.public())
        bus.publish(case_id, "readback", prop.public())
        return prop

    async def confirm(self, proposal_id: str, confirmed: bool, corrections: dict[str, Any] | None = None,
                      language: str = "ta", actor: str = "citizen") -> Proposal:
        prop = self._get(proposal_id, ProposalState.AWAITING_CONFIRMATION)
        if corrections:
            # "Illa, 1,25,000": re-propose with the correction, reading back ONLY the changed fields.
            prop.state = ProposalState.SUPERSEDED
            prop._done.set()
            await self.repo.append(prop.case_id, "readback_corrected", actor, {"proposal": prop.id, **corrections})
            merged = {**prop.changes, **corrections}
            return await self.propose(prop.case_id, prop.action, merged, language, readback_fields=corrections)
        if not confirmed:
            prop.state = ProposalState.REJECTED
            prop._done.set()
            await self.repo.append(prop.case_id, "readback_rejected", actor, {"proposal": prop.id})
            bus.publish(prop.case_id, "proposal_state", prop.public())
            return prop
        prop.state = ProposalState.UNDO_WINDOW
        await self.repo.append(prop.case_id, "readback_confirmed", actor, {"proposal": prop.id})
        bus.publish(prop.case_id, "undo_window", {**prop.public(), "seconds": self.undo_seconds})
        prop._task = asyncio.create_task(self._commit_after_window(prop))
        return prop

    async def undo(self, proposal_id: str, actor: str = "operator") -> Proposal:
        prop = self._get(proposal_id, ProposalState.UNDO_WINDOW)
        if prop._task:
            prop._task.cancel()
        prop.state = ProposalState.UNDONE
        prop._done.set()
        await self.repo.append(prop.case_id, "write_undone", actor, {"proposal": prop.id})
        bus.publish(prop.case_id, "proposal_state", prop.public())
        return prop

    async def commit_now(self, proposal_id: str) -> Proposal:
        """Skip the remaining undo window (operator 'commit now' button / tests)."""
        prop = self._get(proposal_id, ProposalState.UNDO_WINDOW)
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

    def _get(self, proposal_id: str, state: ProposalState) -> Proposal:
        prop = self._proposals.get(proposal_id)
        if prop is None:
            raise KeyError(proposal_id)
        if prop.state != state:
            raise PolicyViolation("bad_state", f"proposal {proposal_id} is {prop.state.value}, expected {state.value}")
        return prop

    async def _commit_after_window(self, prop: Proposal) -> None:
        try:
            await asyncio.sleep(self.undo_seconds)
        except asyncio.CancelledError:
            return
        await self._commit(prop)

    async def _commit(self, prop: Proposal) -> None:
        await self.policy_check(prop.case_id, prop.action, prop.changes)  # re-check: state may have changed
        prop.result = await self._committers[prop.action](prop.case_id, prop.changes)
        prop.state = ProposalState.COMMITTED
        prop._done.set()
        await self.repo.append(prop.case_id, "write_committed", "agent:guardian",
                               {"proposal": prop.id, "action": prop.action, "changes": prop.changes,
                                "result": prop.result})
        bus.publish(prop.case_id, "proposal_state", prop.public())
