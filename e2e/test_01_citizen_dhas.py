"""Scenario 1: a citizen's DHAS claim, end to end across both live servers.

dev login -> consents -> SSE chat (cardiac CABG, Riverside General Hospital, income 90000, ration card, claim
110000) -> follow-up question -> documents (generated JPEG + PDF, each <= 200 KB) -> step-up -> portal link (real
OAuth + PKCE on the portal: login, dev OTP, consent, code captured from the redirect) -> approval card -> "yes" ->
undo window -> the draft job saves the draft on the portal (headless browser) -> draft_saved -> the citizen submits
on the portal (declaration + OTP) -> ARN -> signed webhook -> backend `submitted` -> portal clock -> query_raised
(notification) -> the citizen responds on the portal -> approved -> completed (backend follows every step)."""
from __future__ import annotations

from e2e_support import (
    PORTAL_REDIRECT,
    ApiSession,
    PortalBrowser,
    cards,
    jpeg,
    pdf,
    reply,
    tools,
    wait_for,
)

DOCS = {"ration_card": "jpeg", "aadhaar": "jpeg", "hospital_estimate": "pdf", "income_certificate": "pdf"}


def test_citizen_dhas_claim_to_completed(servers):
    citizen = ApiSession.login(servers.api, "citizen", phone="+919000000001", name="Murugesan")
    portal = PortalBrowser(servers.portal)
    me = citizen.ok("GET", "/api/me")
    assert me["role"] == "citizen" and me["self_client_id"]
    client_id = me["self_client_id"]

    # ---- consents (assist is required before the assistant answers)
    conv = citizen.ok("POST", "/api/conversations", json={})
    r = citizen.post(f"/api/conversations/{conv['id']}/messages", json={"text": "hello", "idempotency_key": "c0"})
    assert any(e == "error" and d["code"] == "consent_required" for e, d in _sse(r.text))
    citizen.consent(client_id, "assist", "portal_draft", "notify")
    consents = citizen.ok("GET", "/api/consents", params={"client_id": client_id})
    assert {c["purpose"] for c in (consents if isinstance(consents, list) else consents.get("items", []))} >= {
        "assist", "portal_draft"}

    # ---- SSE chat: the facts in one message, then the follow-up question the assistant asks
    ev = citizen.say(conv["id"], "I need help with a hospital claim for my father. Patient name is Murugesan. "
                                 "It is a Cardiac CABG at Riverside General Hospital, our income is 90000, "
                                 "ration card number ABCD123456, claim amount 110000.")
    assert ev[0][0] == "user_message"
    assert ("start_application", "done") in tools(ev), tools(ev)
    assert any(e == "delta" for e, _ in ev)
    # the rule facts are complete, so the rules decide at once (and cite the rules they used) ...
    elig = cards(ev, "eligibility")
    # ... and the assistant follows up on the one detail still missing
    assert "district" in reply(ev).lower(), reply(ev)
    ev = citizen.say(conv["id"], "North District")
    assert elig and elig[0]["data"]["outcome"] == "eligible", reply(ev)
    assert {"R-303", "R-306"} <= set(elig[0]["data"]["cited_rules"])
    assert cards(ev, "documents_needed"), reply(ev)
    case_id = citizen.ok("GET", f"/api/conversations/{conv['id']}")["case_id"]
    case = citizen.case(case_id)
    assert case["scheme"] == "DHAS" and case["status"] == "documents"
    assert case["facts"]["claim_amount"] == 110000 and case["facts"]["annual_family_income"] == 90000
    assert case["facts"]["hospital"] == "Riverside General Hospital" and case["facts"]["package"] == "Cardiac CABG"
    assert case["facts"]["ration_card_number"] == "ABCD123456" and case["facts"]["mobile"] == "9000000001"

    # ---- documents: generated JPEG and PDF files, each <= 200 KB
    for i, (doc_type, kind) in enumerate(DOCS.items()):
        data = jpeg(f"s1-{doc_type}") if kind == "jpeg" else pdf([f"Demo {doc_type} for Murugesan", f"ref S1-{i}"])
        assert len(data) <= 200 * 1024
        mime, name = ("image/jpeg", f"{doc_type}.jpg") if kind == "jpeg" else ("application/pdf", f"{doc_type}.pdf")
        d = citizen.ok("POST", f"/api/cases/{case_id}/documents", data={"doc_type": doc_type},
                       files={"file": (name, data, mime)})
        assert d["status"] == "verified" and d["doc_type"] == doc_type and d["bytes"] <= 200 * 1024, d

    # ---- documents done: no portal link yet -> the assistant asks to link the portal account
    ev = citizen.say(conv["id"], "done, uploaded all")
    assert cards(ev, "link_portal"), (reply(ev), tools(ev))

    # ---- step-up, then the real OAuth + PKCE link on the portal
    r = citizen.post("/api/portal-links/start", json={"client_id": client_id, "redirect_uri": PORTAL_REDIRECT})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required"
    up = citizen.ok("POST", "/api/me/step-up", json={"otp_token": "123456"})
    assert up["step_up_until"]
    start = citizen.ok("POST", "/api/portal-links/start", json={"client_id": client_id,
                                                                "redirect_uri": PORTAL_REDIRECT})
    assert start["authorize_url"].startswith(servers.portal + "/oauth/authorize?")
    got = portal.authorize(start["authorize_url"], mobile="9000000001")
    link = citizen.ok("POST", "/api/portal-links/complete", json={"code": got["code"], "state": got["state"]})
    assert link["status"] == "active"
    links = citizen.ok("GET", "/api/portal-links", params={"client_id": client_id})
    assert [lk["status"] for lk in links] == ["active"]

    # ---- approval card -> confirm -> undo window -> draft job (headless browser on the portal)
    ev = citizen.say(conv["id"], "done")
    approval = cards(ev, "approval")
    assert approval, (reply(ev), tools(ev))
    data = approval[0]["data"]
    assert data["scheme"] == "DHAS" and data["proposal_id"] and data["left_for_citizen"]
    fields = {f["key"]: f["value"] for f in data["fields"]}
    assert fields["claim_amount"] == 110000 and fields["beneficiary_name"] == "Murugesan"
    ev = citizen.say(conv["id"], "yes")
    assert ("confirm_proposal", "done") in tools(ev), tools(ev)
    prop = citizen.ok("GET", f"/api/proposals/{data['proposal_id']}")
    assert prop["state"] in {"undo_window", "committed"}

    def saved():
        c = citizen.case(case_id)
        assert c["status"] not in {"failed"}, c
        return c if c["status"] == "draft_saved" else None

    case = wait_for(saved, timeout=120, interval=1, what="draft_saved")
    draft = case["portal_draft"]
    assert draft and draft["draft_ref"].startswith("DRF-") and draft["state"] == "draft"
    ref = draft["draft_ref"]
    msgs = citizen.ok("GET", f"/api/conversations/{conv['id']}/messages")
    assert any(c["type"] == "draft_saved" and c["data"]["draft_ref"] == ref for m in msgs for c in m["cards"])
    notes = citizen.ok("GET", "/api/notifications")
    assert any(n["kind"] == "draft_saved" for n in notes), [n["kind"] for n in notes]

    # ---- the citizen (not the agent) submits on the portal: DHAS has no fee
    portal.login("9000000001")
    my = portal.http.get("/my")
    assert ref in my.text
    app_page = portal.http.get(f"/my/applications/{ref}")
    assert app_page.status_code == 200 and "Murugesan" in app_page.text
    review = portal.http.get(f"/services/DHAS/apply?draft={ref}&step=4")
    # the agent filled every field and uploaded every document: nothing is left "to complete"
    assert "Rs 1,10,000" in review.text and "Riverside General Hospital" in review.text, review.text[:2000]
    assert 'id="review-missing"' not in review.text
    assert 'id="btn-submit"' in review.text  # the citizen's own session can submit (a delegated one cannot)
    arn = portal.submit(ref)
    assert arn.startswith("DS-DHAS-2026-")

    case = wait_for(lambda: (c := citizen.case(case_id))["status"] == "submitted" and c,
                    timeout=30, what="webhook -> submitted")
    assert case["arn"] == arn and case["portal_draft"]["arn"] == arn

    # ---- status clock: under_review -> query_raised (notification) -> respond -> approved -> completed
    portal.advance(2)
    wait_for(lambda: citizen.case(case_id)["status"] == "under_review", timeout=30, what="under_review")
    portal.advance(2)
    assert portal.status(arn) == "query_raised"
    wait_for(lambda: citizen.case(case_id)["status"] == "query_raised", timeout=30, what="query_raised")
    notes = wait_for(lambda: [n for n in citizen.ok("GET", "/api/notifications") if n["kind"] == "status_query_raised"],
                     timeout=30, what="query_raised notification")
    assert notes[0]["case_id"] == case_id and arn in notes[0]["body"], notes[0]
    assert "whatsapp" in notes[0]["channels"]  # the WhatsApp template is sent (simulated offline)
    read = citizen.ok("POST", f"/api/notifications/{notes[0]['id']}/read")
    assert read["read"] is True
    portal.respond(ref, "Discharge summary attached at the hospital desk.")
    assert portal.status(arn) == "under_review"
    wait_for(lambda: citizen.case(case_id)["status"] == "under_review", timeout=30, what="back to under_review")
    portal.advance(1)
    wait_for(lambda: citizen.case(case_id)["status"] == "approved", timeout=30, what="approved")
    portal.advance(2)
    case = wait_for(lambda: (c := citizen.case(case_id))["status"] == "completed" and c, timeout=30,
                    what="completed")
    assert case["portal_draft"]["status"] == "completed"
    kinds = {n["kind"] for n in citizen.ok("GET", "/api/notifications")}
    assert {"draft_saved", "status_submitted", "status_under_review", "status_query_raised", "status_approved",
            "status_completed"} <= kinds, kinds

    stats = portal.http.get("/dev/stats").json()  # every status change reached the backend, none failed
    assert stats["webhooks_delivered"] >= 6 and stats["webhooks_failed"] == 0, stats

    timeline = citizen.ok("GET", f"/api/cases/{case_id}/timeline")
    events = timeline["events"] if isinstance(timeline, dict) else timeline
    names = [e["kind"] for e in events]
    for k in ("eligibility_decided", "document_checked", "draft_saved"):
        assert k in names, (k, names)
    citizen.close()
    portal.close()


def _sse(text: str):
    from e2e_support import parse_sse

    return parse_sse(text)
