"""Scenario 3: a CSC operator imports a client's WhatsApp chat export.

op1 creates the client -> uploads a WhatsApp "Export chat" ZIP (chat text + a JPEG + a PDF + an .opus voice note)
for a date range and one sender -> the background job extracts facts/documents/needs/notes -> the operator applies
the reviewed items -> a DIC case with the facts and documents -> the portal is linked for the client (real OAuth)
-> the assistant shows the DIC approval card. Scope: officer.north (D-NORTH) sees the case, D-SOUTH's officer
does not."""
from __future__ import annotations

import secrets

from e2e_support import (
    PORTAL_REDIRECT,
    ApiSession,
    PortalBrowser,
    cards,
    jpeg,
    pdf,
    reply,
    unique_phone,
    wait_for,
    whatsapp_export,
)

NAME = "Kavitha Raman"
CHAT = f"""20/11/26, 18:00 - {NAME}: Before anything else: our income is 1 lakh
01/12/26, 10:15 - {NAME}: Hello, I need an income certificate. My name is {NAME}
01/12/26, 10:16 - {NAME}: Father name is Raman Selvam
01/12/26, 10:17 - {NAME}: I was born on 1994-04-12
01/12/26, 10:18 - {NAME}: Address is 12 Temple Street, North Town
01/12/26, 10:19 - {NAME}: our income is 80000 from farming
02/12/26, 09:00 - {NAME}: I need it for college admission
02/12/26, 09:05 - {NAME}: IMG-20261202-WA0001.jpg (file attached)
aadhaar
02/12/26, 09:06 - {NAME}: DOC-20261202-WA0002.pdf (file attached)
ration card
03/12/26, 11:00 - {NAME}: PTT-20261203-WA0003.opus (file attached)
03/12/26, 11:02 - North e-Sevai: Noted. Is the income 5000?
05/12/26, 08:00 - {NAME}: Sorry, the income is 95000 now
"""


def test_csc_whatsapp_import_to_dic_approval(servers):
    op = ApiSession.login(servers.api, "csc_operator")
    north = ApiSession.login(servers.api, "district_officer")
    south = ApiSession.login(servers.api, "district_officer", email="officer.south@demo.local", district_id="D-SOUTH")
    phone = unique_phone()[3:]
    client = op.ok("POST", "/api/clients", json={"name": NAME, "phone": phone, "language": "en",
                                                  "district_id": "D-NORTH"})

    media = {"IMG-20261202-WA0001.jpg": jpeg("s3-aadhaar"),
             "DOC-20261202-WA0002.pdf": pdf(["Ration card (demo)", f"Card holder {NAME}", secrets.token_hex(4)]),
             "PTT-20261203-WA0003.opus": b"OggS\x00\x02" + secrets.token_bytes(2048)}
    zip_bytes = whatsapp_export(CHAT, media, f"WhatsApp Chat with {NAME}.txt")

    # ---- consent is required (or confirmed with the upload)
    form = {"client_id": client["id"], "date_from": "2026-12-01", "date_to": "2026-12-03", "sender": NAME}
    r = op.post("/api/imports/whatsapp", data=form, files={"file": ("export.zip", zip_bytes, "application/zip")})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "consent_required", r.text
    r = op.post("/api/imports/whatsapp", data={**form, "consent_confirmed": "true"},
                files={"file": ("chat.txt", b"not a zip", "text/plain")})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_a_zip", r.text
    started = op.ok("POST", "/api/imports/whatsapp", data={**form, "consent_confirmed": "true"},
                    files={"file": ("export.zip", zip_bytes, "application/zip")})
    assert started["status"] == "processing"
    imp = wait_for(lambda: (i := op.ok("GET", f"/api/imports/{started['id']}"))["status"] != "processing" and i,
                   timeout=60, what="import ready")
    assert imp["status"] == "ready", imp
    assert imp["client_id"] == client["id"] and imp["date_from"] == "2026-12-01" and imp["sender"] == NAME
    assert "DIC" in imp["needs"] or any(i["kind"] == "need" and i["value"] == "DIC" for i in imp["items"]), imp
    items = imp["items"]
    facts = {}
    for i in items:
        if i["kind"] == "fact":
            facts.setdefault(i["field"], []).append(str(i["value"]))
            assert i["source"]["ts"].startswith(("2026-12-01", "2026-12-02", "2026-12-03")), i  # date range
            assert i["source"]["sender"] == NAME, i  # sender filter
    assert facts["annual_family_income"] == ["80000"], facts  # 1 lakh (before), 5000 (operator), 95000 (after): out
    assert facts["applicant_name"] == [NAME] and facts["purpose"] and facts["address"], facts
    docs = [i for i in items if i["kind"] == "document"]
    assert sorted(d["doc_type"] for d in docs) == ["aadhaar", "ration_card"], docs
    notes = [i for i in items if i["kind"] == "note"]
    assert notes and "transcription unavailable offline" in str(notes[0].get("value") or notes[0].get("text")), notes

    # ---- apply the reviewed items -> a DIC case with facts and documents
    res = op.ok("POST", f"/api/imports/{imp['id']}/apply", json={"item_ids": [i["id"] for i in items],
                                                                 "scheme": "DIC"})
    case_id = res["case_id"]
    assert len(res["documents"]) == 2 and all(d["status"] == "verified" for d in res["documents"]), res
    case = op.case(case_id)
    f = case["facts"]
    assert case["scheme"] == "DIC" and case["client_id"] == client["id"]
    assert f["applicant_name"] == NAME and f["annual_family_income"] == 80000 and f["date_of_birth"] == "1994-04-12"
    assert f["father_or_spouse_name"] == "Raman Selvam" and f["income_source"] == "Farming"
    assert f["district"] == "North District" and f["mobile"] == phone and f["purpose"]
    assert {d["doc_type"] for d in case["documents"]} >= {"aadhaar", "ration_card"}
    after = op.ok("GET", f"/api/imports/{imp['id']}")
    assert after["case_id"] == case_id and all(i["applied"] for i in after["items"] if i["id"] in res["applied"])

    # ---- link the client's portal account (the operator starts it; the citizen logs in and allows on the portal)
    op.consent(client["id"], "assist", "portal_draft")
    start = op.ok("POST", "/api/portal-links/start", json={"client_id": client["id"], "redirect_uri": PORTAL_REDIRECT})
    browser = PortalBrowser(servers.portal)
    got = browser.authorize(start["authorize_url"], mobile="9000000002")
    browser.close()
    assert op.ok("POST", "/api/portal-links/complete", json=got)["status"] == "active"

    # ---- the assistant on the case: rules -> documents -> DIC approval card
    conv = op.ok("POST", "/api/conversations", json={"client_id": client["id"], "case_id": case_id})
    ev = op.say(conv["id"], "Please continue the income certificate")
    elig = cards(ev, "eligibility")
    assert elig and elig[0]["data"]["outcome"] == "eligible", reply(ev)
    ev = op.say(conv["id"], "done, the rest she will add on the portal")
    approval = cards(ev, "approval")
    assert approval, reply(ev)
    data = approval[0]["data"]
    assert data["scheme"] == "DIC" and data["proposal_id"]
    values = {x["key"]: x["value"] for x in data["fields"]}
    assert values["applicant_name"] == NAME and values["annual_family_income"] == 80000
    left = " ".join(data["left_for_citizen"]).lower()
    assert "60" in left and "address proof" in left, left  # the fee and the missing documents are left for her
    assert op.case(case_id)["status"] == "readback"

    # ---- scope: officer.north (D-NORTH) sees the case; D-SOUTH's officer does not
    assert north.ok("GET", f"/api/cases/{case_id}")["id"] == case_id
    assert case_id in [c["id"] for c in north.ok("GET", "/api/officer/cases")]
    r = south.get(f"/api/cases/{case_id}")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "forbidden", r.text
    assert case_id not in [c["id"] for c in south.ok("GET", "/api/officer/cases")]
    assert case_id not in [c["id"] for c in south.ok("GET", "/api/cases")]
    assert south.get(f"/api/imports/{imp['id']}").status_code == 403
    assert south.get(f"/api/clients/{client['id']}").status_code == 403
    for s in (op, north, south):
        s.close()
