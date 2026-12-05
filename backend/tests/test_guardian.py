import asyncio

import pytest

from app.guardian.guardian import Guardian, PolicyViolation, ProposalState
from app.store.models import utcnow
from tests.conftest import GOOD_FACTS


async def _ready_case(repo):
    case = await repo.create_case()
    docs = {d: {"status": "verified"} for d in ["ration_card", "aadhaar", "hospital_estimate", "income_certificate"]}
    await repo.update_case(case.id, facts=GOOD_FACTS, documents=docs, consent_at=utcnow(),
                           decision={"outcome": "eligible", "missing_documents": []})
    return case


async def test_submit_blocked_without_consent(repo):
    g = Guardian(repo, 0.05)
    committed = []
    g.register("submit_application", lambda cid, ch: _rec(committed, cid))
    case = await repo.create_case()
    with pytest.raises(PolicyViolation) as e:
        await g.propose(case.id, "submit_application", {})
    assert e.value.code == "no_consent"


async def _rec(lst, cid):
    lst.append(cid)
    return {"ok": True}


async def test_confirm_then_commit_after_window(repo):
    g = Guardian(repo, 0.05)
    committed: list[str] = []
    g.register("submit_application", lambda cid, ch: _rec(committed, cid))
    case = await _ready_case(repo)
    p = await g.propose(case.id, "submit_application", {"claim_amount": 120000})
    await g.confirm(p.id, True)
    assert p.state == ProposalState.UNDO_WINDOW and not committed
    await g.wait(p.id)
    assert p.state == ProposalState.COMMITTED and committed == [case.id]
    assert await repo.verify_chain(case.id)


async def test_undo_within_window_prevents_commit(repo):
    g = Guardian(repo, 0.2)
    committed: list[str] = []
    g.register("submit_application", lambda cid, ch: _rec(committed, cid))
    case = await _ready_case(repo)
    p = await g.propose(case.id, "submit_application", {})
    await g.confirm(p.id, True)
    await g.undo(p.id)
    await asyncio.sleep(0.3)
    assert p.state == ProposalState.UNDONE and not committed


async def test_correction_reads_back_only_changed_field(repo):
    g = Guardian(repo, 0.05)
    g.register("submit_application", lambda cid, ch: _rec([], cid))
    case = await _ready_case(repo)
    p = await g.propose(case.id, "submit_application", {"beneficiary_name": "Murugesan", "claim_amount": 120000}, "en")
    p2 = await g.confirm(p.id, False, {"claim_amount": 125000}, "en")
    assert p.state == ProposalState.SUPERSEDED
    assert "₹1,25,000" in p2.readback and "Murugesan" not in p2.readback
    assert p2.changes == {"beneficiary_name": "Murugesan", "claim_amount": 125000}


async def test_audit_chain_detects_tampering(repo):
    case = await repo.create_case()
    await repo.append(case.id, "x", "system", {"a": 1})
    assert await repo.verify_chain(case.id)
    from sqlalchemy import update

    from app.store.models import AuditEvent
    async with repo.sessions() as s:
        await s.execute(update(AuditEvent).where(AuditEvent.kind == "x").values(payload={"a": 2}))
        await s.commit()
    assert not await repo.verify_chain(case.id)


async def test_audit_masks_aadhaar(repo):
    case = await repo.create_case()
    await repo.append(case.id, "otp_entered", "operator", {"otp": "123456", "note": "aadhaar 234123412346"})
    ev = (await repo.events(case.id))[-1]
    assert ev.payload == {"otp": "******", "note": "aadhaar XXXX-XXXX-2346"}
