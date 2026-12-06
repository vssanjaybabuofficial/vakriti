"""M5: ToolRouter, save_portal_draft through the Guardian (policy, persistence across a new Guardian instance,
restart sweeper), the draft job with a fake portal agent, and portal status sync (M10)."""
import asyncio
import hashlib
import hmac
import io
import json
from typing import ClassVar

import pytest
from PIL import Image
from sqlalchemy import select

from app import consents
from app.agents.supervisor import CaseStatus, can_transition
from app.assistant.drafts import ACTION, DraftService
from app.assistant.tools import ToolContext
from app.guardian.guardian import Guardian, PolicyViolation, ProposalState
from app.store.entities import Job, Notification, PortalDraft, PortalLink
from app.store.models import utcnow
from tests.conftest import hdr, login

DHAS_FACTS = {"beneficiary_name": "Murugesan", "ration_card_number": "ABCD123456", "annual_family_income": 90000,
              "hospital": "Lakeside Heart Centre", "package": "Cardiac CABG", "claim_amount": 120000,
              "district": "North District", "mobile": "9000000001"}


def png(seed: int = 0) -> bytes:
    img = Image.new("RGB", (600, 400), (200, 180, 160))
    for x in range(0, 600, 7):
        for y in range(0, 400, 50):
            img.putpixel((x, (y + seed * 13) % 400), (seed * 40 % 255, 10, 10))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


async def ready_case(core, *, consent=True, link=True, docs=True, phone="+919000000001"):
    user = await core.users.dev_login({"role": "citizen", "phone": phone, "name": "Murugesan"})
    client = await core.cases.client(user.self_client_id)
    case = await core.cases.create(user, client, "DHAS", "app")
    await core.cases.set_facts(case.id, DHAS_FACTS, "test", user.id)
    if docs:
        case = await core.repo.get_case(case.id)
        for i, d in enumerate(("ration_card", "aadhaar", "hospital_estimate", "income_certificate")):
            await core.documents.add(case, png(i + len(phone)), "image/png", d, "app", user.id)
    await core.cases.check_eligibility(case.id)
    if consent:
        await consents.record(core.repo, client.id, "portal_draft", True, "en", "v1", user.id, "citizen")
    if link:
        async with core.repo.sessions() as s:
            s.add(PortalLink(client_id=client.id, user_id=user.id, status="active",
                             refresh_token_enc=core.portal_links.cipher.encrypt("rt-1")))
            await s.commit()
    return user, client, await core.repo.get_case(case.id)


# ---------------------------------------------------------------- case status
def test_case_status_values_and_transitions():
    assert {s.value for s in CaseStatus} == {
        "intake", "eligibility", "ineligible", "documents", "readback", "on_hold_review", "draft_saving",
        "draft_saved", "submitted", "under_review", "query_raised", "approved", "completed", "rejected", "failed"}
    assert can_transition("documents", "readback") and can_transition("readback", "draft_saving")
    assert not can_transition("intake", "draft_saved")


# ---------------------------------------------------------------- ToolRouter
async def test_tool_router_authority_and_cards(services):
    user, client, case = await ready_case(services, link=False)
    router = services.router
    names = {d.name for d in router.declarations("citizen")}
    assert {"set_facts", "propose_draft", "confirm_proposal", "flag_fraud_intent"} <= names
    officer_names = {d.name for d in router.declarations("district_officer")}
    assert "propose_draft" not in officer_names and "set_facts" not in officer_names
    # an officer's tool call outside the manifest is denied before it runs
    ctx = ToolContext(case_id=case.id, user=user, role="district_officer")
    assert (await router.call(ctx, "set_facts", {"facts": {"claim_amount": 1}}))["error"] == "not_allowed"
    # scheme-generated set_facts schema: hidden fields are not offered to the model
    decl = next(d for d in router.declarations("citizen", services.cases.scheme_of(case)) if d.name == "set_facts")
    props = decl.parameters.properties["facts"].properties
    assert "claim_amount" in props and "state" not in props
    # no portal link -> blocked with a link_portal card (not an exception)
    ctx = ToolContext(case_id=case.id, user=user, role="citizen", client_id=client.id)
    res = await router.call(ctx, "propose_draft", {})
    assert res["blocked"] and res["code"] == "no_portal_link"
    assert ctx.cards == [{"type": "link_portal", "data": {}}]
    # unknown scheme
    res = await router.call(ctx, "start_application", {"scheme": "CMCHIS"})
    assert res["error"] == "unknown_scheme"


async def test_missing_draft_consent_names_real_controls_and_offers_a_button(services):
    """No portal_draft consent: the reply carries a consent action (the apps show a button to the consent section)
    and the wording points at that button, so the model has no reason to invent an 'I Agree' button."""
    pv = PolicyViolation("no_consent", "portal_draft consent has not been given")
    for role, lang, needle in (("citizen", "en", "Tap the button below"), ("citizen", "ta", "கீழே உள்ள பொத்தானை"),
                               ("csc_operator", "en", "Record consent")):
        ctx = ToolContext(role=role, language=lang)
        res = services.router._blocked(ctx, pv)
        assert res["blocked"] and res["code"] == "no_consent" and needle in res["say"]
        card = ctx.cards[-1]
        assert card["type"] == "info" and card["data"]["action"] == "consent"
        assert card["data"]["purpose"] == "portal_draft" and card["data"]["text"] == res["say"]
        assert "I Agree" not in res["say"] and "Grant Consent" not in res["say"]


async def test_tool_router_keeps_prototype_voice_tools(services):
    case = await services.repo.create_case()
    ctx = ToolContext(case_id=case.id, role="concierge", channel="voice")
    res = await services.router.call(ctx, "record_consent", {"language": "ta"})
    assert "error" not in res
    assert (await services.router.call(ctx, "propose_draft", {}))["error"] == "not_allowed"


# ---------------------------------------------------------------- save_portal_draft policy
@pytest.mark.parametrize("missing", ["consent", "link", "checked", "hold", "paused"])
async def test_save_portal_draft_policy_blocks(services, missing):
    user, _client, case = await ready_case(services, consent=missing != "consent", link=missing != "link")
    if missing == "checked":
        await services.repo.update_case(case.id, decision=None)
    if missing == "hold":
        await services.repo.update_case(case.id, status="on_hold_review")
    if missing == "paused":
        await services.portal_links.pause_for_user(user.id, 24)
    with pytest.raises(PolicyViolation) as e:
        await services.drafts.propose(case.id, user, "en")
    assert e.value.code == {"consent": "no_consent", "link": "no_portal_link", "checked": "not_checked",
                            "hold": "on_hold", "paused": "portal_link_paused"}[missing]


async def test_missing_documents_are_left_for_the_citizen_not_blocking(services):
    user, _client, case = await ready_case(services, docs=False)
    data = await services.drafts.propose(case.id, user, "en")
    assert data["proposal_id"]
    left = " ".join(data["left_for_citizen"])
    assert "Ration card" in left and "review" in left.lower()


async def test_draft_propose_endpoint_409(api, services):
    h = await login(api, "citizen")
    me = (await api.get("/api/me", headers=hdr(h))).json()
    case = (await api.post("/api/cases", headers=hdr(h), json={"client_id": me["self_client_id"],
                                                                "scheme": "DHAS"})).json()
    r = await api.post(f"/api/cases/{case['id']}/draft/propose", headers=hdr(h))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "missing_facts"


# ---------------------------------------------------------------- persistence across Guardian instances
async def test_proposal_survives_a_new_guardian_instance(services, monkeypatch):
    monkeypatch.setattr(services.drafts.s, "draft_undo_seconds", 0.5)  # the restarted instances' undo window
    user, _client, case = await ready_case(services)
    data = await services.drafts.propose(case.id, user, "en")
    pid = data["proposal_id"]

    # "restart": a brand-new Guardian (and DraftService registering the committer) on the same database
    g2 = Guardian(services.repo, 0.05)
    DraftService(services.repo, g2, services.cases, services.worker, services.portal_links, services.drafts.s,
                 checks=services.checks)
    prop = await g2.fetch(pid)
    assert prop.state == ProposalState.AWAITING_CONFIRMATION and prop.action == ACTION
    assert prop.audience == "citizen" and prop.left_for_citizen
    prop = await g2.confirm(pid, True, language="en")
    assert prop.state == ProposalState.UNDO_WINDOW
    # g2's process "dies" before its window ends: its timer goes with it. (Left running, g2 and g3 raced to commit
    # at the same instant and g3.wait() could time out: the intermittent failure seen in full-suite runs.)
    prop._task.cancel()
    # the old instance cannot confirm or undo it any more (compare-and-set on the row)
    with pytest.raises(PolicyViolation):
        await services.guardian.confirm(pid, True)

    # another restart while inside the undo window: the sweeper re-arms and commits it
    g3 = Guardian(services.repo, 0.05)
    DraftService(services.repo, g3, services.cases, services.worker, services.portal_links, services.drafts.s,
                 checks=services.checks)
    assert await g3.sweep() == 1
    done = await asyncio.wait_for(g3.wait(pid), 15)
    assert done.state == ProposalState.COMMITTED and done.result["queued"]
    async with services.repo.sessions() as s:
        jobs = (await s.execute(select(Job).where(Job.kind == "portal_draft"))).scalars().all()
    assert len(jobs) == 1
    assert (await services.repo.get_case(case.id)).status == "draft_saving"


async def test_two_instances_racing_to_commit_both_release_their_waiters(services, monkeypatch):
    """Two live instances arm the same undo window: one commits, the other's compare-and-set fails; the loser
    must take the final state from the database instead of leaving its waiters hanging."""
    monkeypatch.setattr(services.drafts.s, "draft_undo_seconds", 0.3)
    user, _client, case = await ready_case(services)
    pid = (await services.drafts.propose(case.id, user, "en"))["proposal_id"]
    g2, g3 = Guardian(services.repo, 0.05), Guardian(services.repo, 0.05)
    for g in (g2, g3):
        DraftService(services.repo, g, services.cases, services.worker, services.portal_links, services.drafts.s,
                     checks=services.checks)
    await g2.confirm(pid, True, language="en")
    assert await g3.sweep() == 1
    a, b = await asyncio.wait_for(asyncio.gather(g2.wait(pid), g3.wait(pid)), 10)
    assert a.state == b.state == ProposalState.COMMITTED and a.result == b.result and a.result["queued"]
    async with services.repo.sessions() as s:
        assert len((await s.execute(select(Job).where(Job.kind == "portal_draft"))).scalars().all()) == 1


async def test_undo_inside_window(services):
    user, _client, case = await ready_case(services)
    pid = (await services.drafts.propose(case.id, user, "en"))["proposal_id"]
    await services.guardian.confirm(pid, True, language="en")
    prop = await services.guardian.undo(pid)
    assert prop.state == ProposalState.UNDONE
    await asyncio.sleep(0)
    async with services.repo.sessions() as s:
        assert (await s.execute(select(Job))).scalars().first() is None


# ---------------------------------------------------------------- the draft job + status sync
class FakeAgent:
    calls: ClassVar[list] = []

    def __init__(self, scheme):
        self.scheme = scheme

    async def save_draft(self, facts, documents, access_token, client, existing_ref, on_event=None):
        FakeAgent.calls.append({"facts": dict(facts), "docs": [d.doc_type for d in documents],
                                "token": access_token, "existing": existing_ref})
        ref = existing_ref or "DRF-0001"
        return {"draft_ref": ref, "portal_url": f"http://portal.test/my/applications/{ref}", "metrics": {}}


async def test_draft_job_saves_and_status_sync(services, monkeypatch):
    FakeAgent.calls = []
    services.drafts.agent_factory = FakeAgent

    async def token(link):
        return "access-1"

    monkeypatch.setattr(services.portal_links, "access_token", token)
    user, client, case = await ready_case(services)
    conv = await services.conversations.create(user.id, client.id, case.id)
    pid = (await services.drafts.propose(case.id, user, "en"))["proposal_id"]
    await services.guardian.confirm(pid, True, language="en")
    await services.guardian.commit_now(pid)
    assert await services.worker.run_pending() != []
    assert FakeAgent.calls[0]["token"] == "access-1" and FakeAgent.calls[0]["existing"] is None
    assert sorted(FakeAgent.calls[0]["docs"]) == ["aadhaar", "hospital_estimate", "income_certificate",
                                                  "ration_card"]
    case = await services.repo.get_case(case.id)
    assert case.status == "draft_saved"
    card = await services.cases.card(case)
    assert card["portal_draft"]["draft_ref"] == "DRF-0001" and card["portal_draft"]["state"] == "draft"
    msgs = await services.conversations.messages(conv.id)
    assert msgs[-1].cards[0]["type"] == "draft_saved"
    # repeating the job (before the citizen submits) is an upsert of the same draft
    await services.drafts.run_job({"case_id": case.id})
    assert FakeAgent.calls[-1]["existing"] == "DRF-0001"

    # the portal webhook (M10): submitted with an ARN -> case status, notification, WhatsApp template (simulated)
    body = json.dumps({"event": "application.submitted", "draft_ref": "DRF-0001", "arn": "DS-DHAS-2026-00001",
                       "status": "submitted", "service_code": "DHAS", "ts": utcnow().isoformat()}).encode()
    res = await services.portal_sync.apply("DRF-0001", "submitted", "DS-DHAS-2026-00001")
    assert res["changed"]
    case = await services.repo.get_case(case.id)
    assert case.status == "submitted" and case.arn == "DS-DHAS-2026-00001" and case.submitted_at
    async with services.repo.sessions() as s:
        notes = (await s.execute(select(Notification).where(Notification.user_id == user.id))).scalars().all()
        draft = (await s.execute(select(PortalDraft))).scalar()
    assert any(n.kind == "status_submitted" for n in notes) and draft.arn == "DS-DHAS-2026-00001"
    assert body  # (the signed HTTP path is covered in test_webhooks)
    # once submitted on the portal the agent never edits it again
    calls = len(FakeAgent.calls)
    assert (await services.drafts.run_job({"case_id": case.id})) == {"skipped": "already_submitted"}
    assert len(FakeAgent.calls) == calls


def sign(body: bytes, secret: str = "dev-portal-webhook-secret") -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
