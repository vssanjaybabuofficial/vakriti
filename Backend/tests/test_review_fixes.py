"""Regression tests for the security / correctness review fixes (one test per finding, named after it)."""
import asyncio
import base64
import io
import os
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app import consents
from app.guardian.guardian import PolicyViolation
from app.security.masking import verhoeff_valid
from app.store.entities import Document, Message, Notification
from app.store.models import Case, utcnow
from tests.conftest import AsgiWebSocket, hdr, login
from tests.test_drafts import FakeAgent, png, ready_case


async def _token(link):
    return "access-1"


def _fake_portal(services, monkeypatch):
    FakeAgent.calls = []
    services.drafts.agent_factory = FakeAgent
    monkeypatch.setattr(services.portal_links, "access_token", _token)


def _valid_aadhaar() -> str:
    return next(str(n) for n in range(234567890120, 234567890200) if verhoeff_valid(str(n)))


# ---------------------------------------------------------------- concierge routes vs 2.0 cases
async def test_concierge_tool_route_refuses_v2_cases(api, services):
    _user, _client, case = await ready_case(services)
    h = await login(api, "citizen")
    before = await services.repo.get_case(case.id)
    for name, args in (("update_case_facts", {"claim_amount": 99999999, "annual_family_income": 99999999}),
                       ("record_consent", {"language": "en"}), ("read_back", {})):
        r = await api.post(f"/api/cases/{case.id}/tool", headers=hdr(h), json={"name": name, "args": args})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "use_assistant", name
    after = await services.repo.get_case(case.id)
    assert after.facts == before.facts and after.decision == before.decision
    r = await api.post(f"/api/cases/{case.id}/transcript", headers=hdr(h), json={"speaker": "vakriti", "text": "x"})
    assert r.status_code == 409


async def test_supervisor_update_facts_on_v2_case_goes_through_case_service(services):
    _user, _client, case = await ready_case(services)
    assert case.decision["outcome"] == "eligible"
    out = await services.supervisor.update_case_facts(case.id, {"claim_amount": -5, "mobile": "abc",
                                                                "annual_family_income": 99999999})
    assert set(out["rejected"]) == {"claim_amount", "mobile"}
    case = await services.repo.get_case(case.id)
    assert case.facts["claim_amount"] == 120000 and case.facts["mobile"] == "9000000001"
    assert case.facts["annual_family_income"] == 99999999 and case.decision is None  # stale decision cleared


async def test_submit_application_is_draft_only_on_v2_and_blocked_on_hold(services):
    _user, _client, case = await ready_case(services)
    with pytest.raises(PolicyViolation) as e:
        await services.guardian.propose(case.id, "submit_application", {})
    assert e.value.code == "draft_only"
    proto = await services.repo.create_case(status="on_hold_review")
    with pytest.raises(PolicyViolation) as e:
        await services.guardian.propose(proto.id, "submit_application", {})
    assert e.value.code == "on_hold"


async def test_confirm_read_back_refuses_another_cases_proposal(api, services):
    _user, _client, vcase = await ready_case(services)
    vh = await login(api, "citizen")
    pid = (await api.post(f"/api/cases/{vcase.id}/draft/propose", headers=hdr(vh), json={})).json()["proposal_id"]
    op = await login(api, "csc_operator")
    own = (await api.post("/api/cases", headers=hdr(op))).json()  # an operator's prototype case
    r = await api.post(f"/api/cases/{own['id']}/tool", headers=hdr(op),
                       json={"name": "confirm_read_back", "args": {"proposal_id": pid, "confirmed": True}})
    assert r.status_code == 200 and r.json()["error"] == "not_allowed"
    assert (await services.guardian.fetch(pid)).state.value == "awaiting_confirmation"


# ---------------------------------------------------------------- officer scope, proposal audience
async def test_officer_cannot_write_on_citizen_clients_or_cases(api, services):
    _user, client, case = await ready_case(services)
    await services.repo.update_case(case.id, district_id="D-NORTH")
    from app.store.entities import Client

    async with services.repo.sessions() as s:
        (await s.get(Client, client.id)).district_id = "D-NORTH"
        await s.commit()
    off = await login(api, "district_officer")
    assert (await api.get(f"/api/cases/{case.id}", headers=hdr(off))).status_code == 200  # still reviews
    r = await api.post("/api/consents", headers=hdr(off), json={"client_id": client.id, "purpose": "portal_draft",
                                                                 "granted": True})
    assert r.status_code == 403
    assert (await api.post("/api/portal-links/start", headers=hdr(off),
                           json={"client_id": client.id})).status_code == 403
    assert (await api.patch(f"/api/clients/{client.id}", headers=hdr(off), json={"phone": "9999999999"})
            ).status_code == 403
    assert (await api.post(f"/api/cases/{case.id}/draft/propose", headers=hdr(off), json={})).status_code == 403


async def test_operator_cannot_confirm_or_commit_a_citizen_card(api, services, monkeypatch):
    _fake_portal(services, monkeypatch)
    _user, _client, case = await ready_case(services)
    await services.repo.update_case(case.id, csc_id="CSC-N-001")  # the citizen's case, served at a CSC
    op = await login(api, "csc_operator")
    data = (await api.post(f"/api/cases/{case.id}/draft/propose", headers=hdr(op), json={})).json()
    assert (await services.guardian.fetch(data["proposal_id"])).audience == "citizen"
    r = await api.post(f"/api/proposals/{data['proposal_id']}/confirm", headers=hdr(op), json={"confirmed": True})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "citizen_must_confirm"
    h = await login(api, "citizen")
    r = await api.post(f"/api/proposals/{data['proposal_id']}/confirm", headers=hdr(h), json={"confirmed": True})
    assert r.json()["state"] == "undo_window"
    assert (await api.post(f"/api/proposals/{data['proposal_id']}/commit", headers=hdr(op))).status_code == 403
    assert (await api.post(f"/api/proposals/{data['proposal_id']}/undo", headers=hdr(op))).status_code == 403
    import app.api.cases as cases_api

    class Remote:
        is_local = False

    monkeypatch.setattr(cases_api, "get_settings", lambda: Remote())
    assert (await api.post(f"/api/proposals/{data['proposal_id']}/commit", headers=hdr(h))).status_code == 404
    assert (await api.post(f"/api/proposals/{data['proposal_id']}/undo", headers=hdr(h))).status_code == 200


# ---------------------------------------------------------------- uploads cannot stall the API
def _incompressible_pdf(pages: int) -> bytes:
    import pikepdf

    pdf = pikepdf.new()
    for _ in range(pages):
        content = b"% " + base64.b85encode(os.urandom(8000)) + b"\n0 0 1 rg 10 10 100 100 re f\n"
        pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 595, 842],
                                                         Contents=pdf.make_stream(content),
                                                         Resources=pikepdf.Dictionary())))
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def test_long_pdf_over_the_limit_is_refused_without_rasterising():
    from app.docs.compress import PdfTooLarge, prepare_upload

    data = _incompressible_pdf(30)
    assert len(data) > 200 * 1024
    t = time.perf_counter()
    with pytest.raises(PdfTooLarge, match="30 pages"):
        prepare_upload(data, "application/pdf", 200 * 1024)
    assert time.perf_counter() - t < 10


async def test_document_preparation_runs_off_the_event_loop(services, monkeypatch):
    import app.docs.service as doc_service
    from app.docs.compress import PdfTooLarge

    def slow_prepare(*_a, **_k):
        time.sleep(0.6)  # CPU-bound work stand-in
        raise PdfTooLarge("too big")

    monkeypatch.setattr(doc_service, "prepare_upload", slow_prepare)
    _user, _client, case = await ready_case(services, docs=False)
    task = asyncio.create_task(services.documents.add(case, png(1), "image/png", "aadhaar", "app", None))
    t = time.perf_counter()
    await asyncio.sleep(0.05)
    assert time.perf_counter() - t < 0.4  # the loop kept running while the upload was prepared
    with pytest.raises(ValueError, match="too big"):
        await task


# ---------------------------------------------------------------- Aadhaar never persisted in chat
async def test_chat_aadhaar_is_masked_before_it_is_stored(api, services):
    h = await login(api, "citizen")
    cid = h["_user"]["self_client_id"]
    await api.post("/api/consents", headers=hdr(h), json={"client_id": cid, "purpose": "assist", "granted": True})
    conv = (await api.post("/api/conversations", headers=hdr(h), json={"client_id": cid})).json()
    a = _valid_aadhaar()
    r = await api.post(f"/api/conversations/{conv['id']}/messages", headers=hdr(h),
                       json={"text": f"my aadhaar is {a[:4]} {a[4:8]} {a[8:]}"})
    assert r.status_code == 200
    async with services.repo.sessions() as s:
        rows = (await s.execute(select(Message.text))).scalars().all()
    assert rows and not any(a[:4] in t and a[4:8] in t for t in rows)
    assert any(f"XXXX-XXXX-{a[8:]}" in t for t in rows)
    msgs = (await api.get(f"/api/conversations/{conv['id']}/messages", headers=hdr(h))).json()
    assert not any(a[4:8] in m["text"] for m in msgs)


def test_document_numbers_are_masked():
    from app.docs.service import _masked_numbers

    a = _valid_aadhaar()
    out = _masked_numbers({"aadhaar_number": a, "id": a, "mobile": "9876543210", "bill_no": "INV-77"})
    assert out == {"aadhaar_number": f"XXXX-XXXX-{a[8:]}", "id": f"XXXX-XXXX-{a[8:]}", "mobile": "XXXXXX3210",
                   "bill_no": "INV-77"}


# ---------------------------------------------------------------- citizens never see the fraud evidence
async def test_citizen_sees_only_needs_a_manual_check(api, services):
    from tests.test_drafts import DHAS_FACTS

    user = await services.users.dev_login({"role": "citizen", "phone": "+919000000007", "name": "Murugesan"})
    client = await services.cases.client(user.self_client_id)
    case = await services.cases.create(user, client, "DHAS", "app")
    await services.cases.set_facts(case.id, dict(DHAS_FACTS, annual_family_income=300000, mobile="9000000007"),
                                   "test", user.id)
    await services.cases.check_eligibility(case.id)
    await services.cases.set_facts(case.id, {"annual_family_income": 100000}, "test", user.id)
    assert (await services.repo.get_case(case.id)).status == "on_hold_review"
    h = await login(api, "citizen", phone="+919000000007")
    item = next(c for c in (await api.get("/api/cases", headers=hdr(h))).json() if c["id"] == case.id)
    assert item["hold_reason"] == "needs a manual check" and item["risk"] == {"score": 0, "reasons": []}
    assert item["risk_score"] == 0
    one = (await api.get(f"/api/cases/{case.id}", headers=hdr(h))).json()
    assert one["hold_reason"] == "needs a manual check" and one["risk"]["reasons"] == []
    tl = (await api.get(f"/api/cases/{case.id}/timeline", headers=hdr(h))).json()
    held = [e["payload"] for e in tl["events"] if e["kind"] in {"case_held", "risk_checked"}]
    assert held and all("reasons" not in p and "score" not in p for p in held)
    # staff in scope still see the evidence
    await services.repo.update_case(case.id, district_id="D-NORTH")
    off = await login(api, "district_officer")
    staff = (await api.get(f"/api/cases/{case.id}", headers=hdr(off))).json()
    assert staff["risk"]["reasons"][0]["kind"] == "fact_shopping" and "income" in staff["hold_reason"]
    # the live event stream does not deliver the operator's hold checkpoint (with its reasons) to the citizen
    from app.events import bus
    from app.main import app

    assert any(r.audience == "operator" for r in services.hitl.pending(case.id))
    ws = AsgiWebSocket(app, f"/ws/events/{case.id}")
    await ws.connect()
    await ws.send_json({"type": "auth", "token": h["Authorization"][7:]})
    assert (await ws.receive())["type"] == "auth_ok"
    await asyncio.sleep(0.05)
    services.hitl.open(case.id, services.hitl.pending(case.id)[0].kind, "staff only", audience="operator",
                       detached=True, reasons=["fact_shopping"])
    bus.publish(case.id, "case_card", {"id": case.id, "status": "on_hold_review"})
    frames = [await ws.receive()]
    while frames[-1].get("type") != "case_card":
        frames.append(await ws.receive())
    await ws.disconnect()
    assert not any(f.get("type") == "hitl_open" for f in frames)


# ---------------------------------------------------------------- unscoped console endpoints
async def test_memory_episodes_and_demo_clock_are_scoped(api, services):
    op_n = await login(api, "csc_operator")
    op_s = await login(api, "csc_operator", email="op2@demo.local", csc_id="CSC-S-001")
    admin = await login(api, "platform_admin")
    cl = (await api.post("/api/clients", headers=hdr(op_n), json={"name": "Lakshmi"})).json()
    case = (await api.post("/api/cases", headers=hdr(op_n), json={"client_id": cl["id"], "scheme": "DIC"})).json()
    await services.memory.record_episode("agent:intake", "extract_case_entities", "human",
                                         "corrected beneficiary_name 'Lakshmi'", case_id=case["id"])
    assert (await api.get(f"/api/memory/episodes?case_id={case['id']}", headers=hdr(op_s))).status_code == 403
    assert (await api.get("/api/memory/episodes", headers=hdr(op_s))).status_code == 403
    r = await api.get(f"/api/memory/episodes?case_id={case['id']}", headers=hdr(op_n))
    assert r.status_code == 200 and r.json()
    assert (await api.get("/api/memory/episodes", headers=hdr(admin))).status_code == 200
    for path in ("/api/memory/procedures", "/api/authority", "/api/memory/semantic?q=name"):
        assert (await api.get(path, headers=hdr(op_n))).status_code == 403, path
        assert (await api.get(path, headers=hdr(admin))).status_code == 200, path
    before = services.tracker.clock.now()
    assert (await api.post("/api/tracking/skip?days=30", headers=hdr(op_s))).status_code == 403
    assert services.tracker.clock.now() - before < timedelta(days=1)
    assert (await api.post("/api/tracking/skip?days=1", headers=hdr(admin))).status_code == 200


# ---------------------------------------------------------------- the draft saved is the draft confirmed
async def test_fact_changed_after_confirmation_never_reaches_the_portal(services, monkeypatch):
    _fake_portal(services, monkeypatch)
    user, _client, case = await ready_case(services)
    pid = (await services.drafts.propose(case.id, user, "en"))["proposal_id"]
    await services.guardian.confirm(pid, True, language="en")
    await services.cases.set_facts(case.id, {"beneficiary_name": "Somebody Else"}, "assistant", user.id)
    await services.guardian.commit_now(pid)
    await services.worker.run_pending()
    assert FakeAgent.calls == []
    case = await services.repo.get_case(case.id)
    assert case.status == "documents"
    assert any(e.kind == "draft_skipped" and e.payload["reason"] == "facts_changed"
               for e in await services.repo.events(case.id))


async def test_confirmed_values_are_what_the_job_saves(services, monkeypatch):
    _fake_portal(services, monkeypatch)
    user, _client, case = await ready_case(services)
    pid = (await services.drafts.propose(case.id, user, "en"))["proposal_id"]
    await services.guardian.confirm(pid, True, language="en")
    await services.guardian.commit_now(pid)
    await services.worker.run_pending()
    assert FakeAgent.calls[0]["facts"]["beneficiary_name"] == "Murugesan"


async def test_corrections_on_a_confirmed_proposal_do_not_touch_the_facts(api, services):
    _user, _client, case = await ready_case(services)
    h = await login(api, "citizen")
    pid = (await api.post(f"/api/cases/{case.id}/draft/propose", headers=hdr(h), json={})).json()["proposal_id"]
    assert (await api.post(f"/api/proposals/{pid}/confirm", headers=hdr(h),
                           json={"confirmed": True})).json()["state"] == "undo_window"
    r = await api.post(f"/api/proposals/{pid}/confirm", headers=hdr(h),
                       json={"confirmed": True, "corrections": {"beneficiary_name": "Changed Name"}})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "bad_state"
    assert (await services.repo.get_case(case.id)).facts["beneficiary_name"] == "Murugesan"
    await api.post(f"/api/proposals/{pid}/undo", headers=hdr(h))


# ---------------------------------------------------------------- holds are sticky
async def _hold(services, case_id, prev):
    await services.repo.update_case(case_id, status="on_hold_review", hold_prev_status=prev,
                                    risk_state={"officer_hold": {"note": "check originals"}})


async def test_undo_reject_and_force_do_not_release_a_hold(api, services):
    _user, _client, case = await ready_case(services)
    h = await login(api, "citizen")
    pid = (await api.post(f"/api/cases/{case.id}/draft/propose", headers=hdr(h), json={})).json()["proposal_id"]
    await api.post(f"/api/proposals/{pid}/confirm", headers=hdr(h), json={"confirmed": True})
    await _hold(services, case.id, "readback")
    assert (await api.post(f"/api/proposals/{pid}/undo", headers=hdr(h))).status_code == 200
    assert (await services.repo.get_case(case.id)).status == "on_hold_review"
    r = await api.post(f"/api/cases/{case.id}/draft/propose", headers=hdr(h), json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "on_hold"
    await services.cases.set_status(case.id, "failed", force=True)
    await services.supervisor.check_eligibility(case.id, "DHAS")  # prototype voice tool path
    assert (await services.repo.get_case(case.id)).status == "on_hold_review"


async def test_draft_job_after_a_hold_does_not_save(services, monkeypatch):
    _fake_portal(services, monkeypatch)
    user, _client, case = await ready_case(services)
    pid = (await services.drafts.propose(case.id, user, "en"))["proposal_id"]
    await services.guardian.confirm(pid, True, language="en")
    await services.guardian.commit_now(pid)
    await _hold(services, case.id, "draft_saving")
    await services.worker.run_pending()
    assert FakeAgent.calls == []
    case = await services.repo.get_case(case.id)
    assert case.status == "on_hold_review" and case.hold_prev_status == "documents"


# ---------------------------------------------------------------- live voice on 2.0 cases
async def test_live_voice_on_a_v2_case_uses_the_role_tools(services):
    from app.auth.users import AuthUser
    from app.voice.bridge import LiveCaseSession

    user, _client, case = await ready_case(services)

    async def noop(_):
        return None

    auth = AuthUser(id=user.id, role="citizen", self_client_id=user.self_client_id)
    sess = LiveCaseSession(services.supervisor, case.id, noop, noop, router=services.router, user=auth)
    res = await sess.call_tool("check_eligibility", {"scheme": "CMCHIS"})
    assert res["outcome"] == "eligible"
    case = await services.repo.get_case(case.id)
    assert case.scheme == "DHAS" and case.scheme_version == "dhas_v1" and "scheme" not in case.facts
    assert (await sess.call_tool("read_back", {}))["error"] == "not_allowed"
    assert (await sess.call_tool("update_case_facts", {"state": "XX"}))["error"] == "not_allowed"
    cfg = await sess.config()
    names = {d.name for t in cfg.tools for d in t.function_declarations}
    assert "propose_draft" in names and "read_back" not in names and "submit_application" not in names
    assert "Tamil Nadu" not in cfg.system_instruction and "CMCHIS" not in cfg.system_instruction
    proto = await services.repo.create_case()
    psess = LiveCaseSession(services.supervisor, proto.id, noop, noop, router=services.router)
    assert {d.name for t in (await psess.config()).tools for d in t.function_declarations} >= {"read_back"}


def test_no_real_state_or_scheme_names_in_prompts():
    from app.agents import intake, tracking
    from app.voice import prompts, tools

    text = " ".join([prompts.SYSTEM_INSTRUCTION, prompts.V2_SYSTEM_INSTRUCTION, intake.INTAKE_SYSTEM,
                     tracking.GRIEVANCE_SYSTEM, str(tools.FUNCTIONS)])
    for name in ("Tamil Nadu", "CMCHIS", "PM-JAY", "PMJAY", "CPGRAMS", "Chennai"):
        assert name not in text, name


async def test_registry_offers_only_the_demo_schemes(services):
    with pytest.raises(KeyError):
        services.registry.active("CMCHIS")
    assert services.cases.scheme_of(await services.repo.create_case(scheme="CMCHIS")) is None


# ---------------------------------------------------------------- after submission
async def test_no_draft_after_submission_and_statuses_only_move_forward(api, services, monkeypatch):
    _fake_portal(services, monkeypatch)
    user, _client, case = await ready_case(services)
    pid = (await services.drafts.propose(case.id, user, "en"))["proposal_id"]
    await services.guardian.confirm(pid, True, language="en")
    await services.guardian.commit_now(pid)
    await services.worker.run_pending()
    assert (await services.portal_sync.apply("DRF-0001", "completed", "DS-DHAS-2026-00001"))["changed"]
    h = await login(api, "citizen")
    r = await api.post(f"/api/cases/{case.id}/draft/propose", headers=hdr(h), json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "already_submitted"
    late = await services.portal_sync.apply("DRF-0001", "submitted", "DS-DHAS-2026-00001")
    assert late["changed"] is False and late["ignored"] == "stale"
    assert (await services.repo.get_case(case.id)).status == "completed"


async def test_query_and_answer_still_move_both_ways(services, monkeypatch):
    _fake_portal(services, monkeypatch)
    user, _client, case = await ready_case(services)
    pid = (await services.drafts.propose(case.id, user, "en"))["proposal_id"]
    await services.guardian.confirm(pid, True, language="en")
    await services.guardian.commit_now(pid)
    await services.worker.run_pending()
    for status in ("submitted", "under_review", "query_raised", "under_review", "approved"):
        assert (await services.portal_sync.apply("DRF-0001", status))["changed"], status
    assert not (await services.portal_sync.apply("DRF-0001", "under_review"))["changed"]


# ---------------------------------------------------------------- WhatsApp import apply is idempotent
async def test_whatsapp_import_apply_twice_reuses_the_case(api, services):
    from tests.test_imports_api import _export_zip

    h = await login(api, "csc_operator")
    client = (await api.post("/api/clients", headers=hdr(h), json={"name": "Kavya Raman", "phone": "9876500001",
                                                                    "language": "en", "district_id": "D-NORTH"})).json()
    r = await api.post("/api/imports/whatsapp", headers=hdr(h),
                       data={"client_id": client["id"], "date_from": "2026-05-12", "date_to": "2026-05-12",
                             "consent_confirmed": "true"},
                       files={"file": ("export.zip", _export_zip(), "application/zip")})
    await services.worker.run_pending()
    imp = (await api.get(f"/api/imports/{r.json()['id']}", headers=hdr(h))).json()
    body = {"item_ids": [i["id"] for i in imp["items"]], "scheme": "DIC"}
    a = (await api.post(f"/api/imports/{imp['id']}/apply", headers=hdr(h), json=body)).json()
    b = (await api.post(f"/api/imports/{imp['id']}/apply", headers=hdr(h), json=body)).json()
    c = (await api.post(f"/api/imports/{imp['id']}/apply", headers=hdr(h), json={**body, "case_id": a["case_id"]})
         ).json()
    assert a["case_id"] == b["case_id"] == c["case_id"]
    assert b["applied"] == [] and b["documents"] == [] and set(a["applied"]) <= set(b["rejected"])
    assert {b["rejected"][i] for i in a["applied"]} == {"already applied"}
    async with services.repo.sessions() as s:
        ncases = (await s.execute(select(func.count()).select_from(Case).where(Case.client_id == client["id"])))
        ndocs = (await s.execute(select(func.count()).select_from(Document).where(
            Document.client_id == client["id"], Document.deleted_at.is_(None))))
        ncases, ndocs = ncases.scalar(), ndocs.scalar()
    assert ncases == 1 and ndocs == len(a["documents"])


# ---------------------------------------------------------------- policies
async def test_publishing_a_policy_drafted_on_old_rules_is_refused(api, services):
    from tests.test_policies import _upload

    off = await login(api, "district_officer")
    a = (await _upload(api, off, ["Circular A", "", "R-506: annual_family_income lte 300000"], title="A")).json()
    b = (await _upload(api, off, ["Circular B", "", "R-599: address present"], title="B")).json()
    await services.worker.run_pending()
    assert (await api.post(f"/api/officer/policies/{a['id']}/publish", headers=hdr(off))).status_code == 200
    r = await api.post(f"/api/officer/policies/{b['id']}/publish", headers=hdr(off))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "policy_stale"
    active = services.registry.active("DIC")
    assert any(rule["id"] == "R-506" for rule in active.rules)
    pol = (await api.get(f"/api/officer/policies/{b['id']}", headers=hdr(off))).json()
    assert "base_version" not in (pol["golden"] or {})


# ---------------------------------------------------------------- registry versions across processes
async def test_pinned_version_published_elsewhere_is_loaded_not_replaced(services):
    from app.rules.registry import SchemeRegistry
    from app.store.entities import SchemeVersion

    other = SchemeRegistry(services.repo, ["DHAS", "DEP", "DIC"])  # e.g. the API service, another process
    await other.load()
    body = dict(other.active("DIC").body, version="dic_v9")
    async with services.repo.sessions() as s:
        s.add(SchemeVersion(code="DIC", version="dic_v9", body=body, status="retired", source="test"))
        await s.commit()
    await other.activate("DIC", "dic_v9")
    with pytest.raises(KeyError):
        services.registry.get("DIC", "dic_v9")  # never silently the old active version
    seen = {}

    async def handler(payload):
        seen["version"] = services.registry.get("DIC", "dic_v9").version
        return {}

    services.worker.register("probe", handler)
    job = await services.worker.enqueue("probe", {})
    await services.worker.run(job.id)
    assert seen["version"] == "dic_v9"  # the worker reloaded the registry before the job
    assert (await services.registry.get_pinned("DIC", "dic_v9")).version == "dic_v9"


# ---------------------------------------------------------------- notify consent
async def test_whatsapp_status_updates_need_notify_consent(services):
    user = await services.users.dev_login({"role": "citizen", "phone": "+919000000001"})
    case = await services.repo.create_case(client_id=user.self_client_id, owner_user_id=user.id, scheme="DHAS",
                                           scheme_version="dhas_v1", status="draft_saved")
    n = await services.notifier.notify_case(case, "status_submitted", "t", "b", whatsapp_template="status")
    assert n[0].channels == ["in_app"]
    await consents.record(services.repo, user.self_client_id, "notify", True, "en", "v1", user.id, "citizen")
    n = await services.notifier.notify_case(case, "status_submitted", "t", "b", whatsapp_template="status")
    assert "whatsapp" in n[0].channels
    await consents.record(services.repo, user.self_client_id, "notify", False, "en", "v1", user.id, "citizen")
    n = await services.notifier.notify_case(case, "status_submitted", "t", "b", whatsapp_template="status")
    assert n[0].channels == ["in_app"]
    async with services.repo.sessions() as s:
        assert (await s.execute(select(func.count()).select_from(Notification))).scalar() == 3


# ---------------------------------------------------------------- prototype tracker
async def test_tracker_never_scrapes_v2_cases(services):
    user = await services.users.dev_login({"role": "citizen", "phone": "+919000000001"})
    past = utcnow() - timedelta(days=1)
    v2 = await services.repo.create_case(client_id=user.self_client_id, owner_user_id=user.id, arn="DS-1")
    proto = await services.repo.create_case(arn="TN-1")
    await services.repo.update_case(v2.id, next_check_at=past)
    await services.repo.update_case(proto.id, next_check_at=past)
    due = [c.id for c in await services.repo.cases_due(utcnow())]
    assert proto.id in due and v2.id not in due


async def test_api_case_load_reloads_a_pinned_version_published_elsewhere(services):
    from app.api.common import load_case
    from app.auth.users import AuthUser
    from app.rules.registry import SchemeRegistry
    from app.store.entities import SchemeVersion

    other = SchemeRegistry(services.repo, ["DHAS", "DEP", "DIC"])
    await other.load()
    async with services.repo.sessions() as s:
        s.add(SchemeVersion(code="DEP", version="dep_v9", body=dict(other.active("DEP").body, version="dep_v9"),
                            status="retired", source="test"))
        await s.commit()
    await other.activate("DEP", "dep_v9")
    user = await services.users.dev_login({"role": "citizen", "phone": "+919000000001"})
    case = await services.repo.create_case(client_id=user.self_client_id, owner_user_id=user.id, scheme="DEP",
                                           scheme_version="dep_v9", status="intake")
    assert services.cases.scheme_of(case) is None  # this instance has not seen dep_v9 yet
    await load_case(case.id, AuthUser(id="admin", role="platform_admin"))
    assert services.cases.scheme_of(case).version == "dep_v9"
