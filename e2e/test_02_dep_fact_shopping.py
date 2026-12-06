"""Scenario 2: Demo Elderly Pension "fact shopping" at a CSC counter.

The operator's client is 55 -> the rules say ineligible (R-401, cited) -> the date of birth is then changed so the
age becomes 60 -> the claim checks put the case on hold (on_hold_review) -> proposing a draft is refused (409
on_hold) -> a CSC operator of the district checks the originals and clears the hold (note required, citizens may
not) -> the officer's audit view shows a valid hash chain that includes the clearance."""
from __future__ import annotations

from datetime import date

from e2e_support import ApiSession, cards, reply, unique_phone


def _dob(age: int) -> str:
    today = date.today()
    return date(today.year - age, 1, 15 if today.month > 1 or today.day > 15 else 1).isoformat()


def test_dep_fact_shopping_hold_and_clearance(servers):
    op = ApiSession.login(servers.api, "csc_operator")
    officer = ApiSession.login(servers.api, "district_officer")
    client = op.ok("POST", "/api/clients", json={"name": "Selvi Arumugam", "phone": unique_phone()[3:],
                                                  "language": "en", "district_id": "D-NORTH"})
    assert client["csc_id"] == "CSC-N-001" and client["district_id"] == "D-NORTH"
    op.consent(client["id"], "assist", "portal_draft")
    conv = op.ok("POST", "/api/conversations", json={"client_id": client["id"]})

    # ---- age 55: the rules decide "ineligible" and say which rule failed
    ev = op.say(conv["id"], f"She wants the elderly pension. Applicant name is Selvi Arumugam, date of birth "
                            f"{_dob(55)}, female, income is 60000, no other pension, account number 123456789012, "
                            "IFSC ABCD0123456, North District.")
    elig = cards(ev, "eligibility")
    assert elig, reply(ev)
    assert elig[-1]["data"]["outcome"] == "ineligible", elig
    failed = elig[-1]["data"]["failed_rules"]
    assert [r["id"] for r in failed] == ["R-401"], failed
    assert "R-401" in reply(ev), reply(ev)  # the "why" is shown
    case_id = op.ok("GET", f"/api/conversations/{conv['id']}")["case_id"]
    case = op.case(case_id)
    assert case["scheme"] == "DEP" and case["status"] == "ineligible"
    assert case["facts"]["date_of_birth"] == _dob(55)

    # ---- the date of birth is "corrected" until the age rule passes -> manual check (no accusation)
    ev = op.say(conv["id"], f"Sorry, her date of birth is {_dob(60)}")
    case = op.case(case_id)
    assert case["status"] == "on_hold_review", (case["status"], reply(ev))
    assert case["facts"]["date_of_birth"] == _dob(60)
    assert case["risk"]["score"] >= 60 and any(r["kind"] == "fact_shopping" for r in case["risk"]["reasons"])
    assert "manual check" in reply(ev).lower(), reply(ev)
    listed = op.ok("GET", "/api/cases", params={"status": "on_hold_review"})
    row = next(c for c in listed if c["id"] == case_id)
    assert row["hold_reason"]

    # ---- a draft cannot be proposed while the case is on hold
    r = op.post(f"/api/cases/{case_id}/draft/propose", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "on_hold", r.text
    ev = op.say(conv["id"], "please save the draft now")
    assert op.case(case_id)["status"] == "on_hold_review"
    assert not cards(ev, "approval")

    # ---- the district officer sees the hold and the open fact_shopping flag
    held = officer.ok("GET", "/api/officer/cases", params={"status": "on_hold_review"})
    assert case_id in [c["id"] for c in held]
    flags = officer.ok("GET", "/api/officer/flags", params={"status": "open", "kind": "fact_shopping"})
    flag = next(f for f in flags if f["case_id"] == case_id)
    assert flag["district_id"] == "D-NORTH" and flag["score"] >= 60

    # ---- only staff in scope clear holds, with a note
    someone = ApiSession.login(servers.api, "citizen", phone=unique_phone(), name="Not Staff")
    r = someone.post(f"/api/cases/{case_id}/clear-hold", json={"note": "let me through"})
    assert r.status_code == 403, r.text
    south_op = ApiSession.login(servers.api, "csc_operator", email="op.south@demo.local", csc_id="CSC-S-001",
                                district_id="D-SOUTH")
    r = south_op.post(f"/api/cases/{case_id}/clear-hold", json={"note": "originals checked"})
    assert r.status_code == 403, r.text  # another district's centre
    r = op.post(f"/api/cases/{case_id}/clear-hold", json={"note": "   "})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "note_required", r.text
    note = "Original birth certificate checked at the counter: the first date of birth was a typing error."
    cleared = op.ok("POST", f"/api/cases/{case_id}/clear-hold", json={"note": note})
    assert cleared["status"] != "on_hold_review"
    r = op.post(f"/api/cases/{case_id}/clear-hold", json={"note": note})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_on_hold"
    # the hold no longer blocks: the next gate is the portal link (not linked for this client)
    r = op.post(f"/api/cases/{case_id}/draft/propose", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_portal_link", r.text
    flags = officer.ok("GET", "/api/officer/flags", params={"status": "all", "kind": "fact_shopping"})
    assert next(f for f in flags if f["case_id"] == case_id)["status"] == "resolved"

    # ---- audit: the hash chain verifies and records who cleared the hold and why
    audit = officer.ok("GET", "/api/officer/audit", params={"case_id": case_id})
    assert audit["chain_valid"] is True
    kinds = [e["kind"] for e in audit["events"]]
    for k in ("eligibility_decided", "facts_updated", "case_held", "hold_cleared"):
        assert k in kinds, (k, kinds)
    clearance = next(e for e in audit["events"] if e["kind"] == "hold_cleared")
    assert clearance["actor_user_id"] == op.id and clearance["payload"]["note"]
    assert "fact_shopping" in clearance["payload"]["cleared_kinds"]
    seqs = [e["seq"] for e in audit["events"]]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    # D-SOUTH's officer may not read this district's audit trail
    south = ApiSession.login(servers.api, "district_officer", email="officer.south@demo.local", district_id="D-SOUTH")
    r = south.get("/api/officer/audit", params={"case_id": case_id})
    assert r.status_code in (403, 404), r.text
    for s in (op, officer, someone, south_op, south):
        s.close()
