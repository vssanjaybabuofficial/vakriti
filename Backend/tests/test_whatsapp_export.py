"""M11: WhatsApp chat-export parser (Android / iOS layouts, clocks, date order, multi-line, media markers) and the
import flow end to end with VAKRITI_FAKE_LLM (offline extraction, no transcription, documents, apply, retention)."""
from datetime import date, timedelta

from sqlalchemy import select

from app.imports.whatsapp_export import (
    OFFLINE_TRANSCRIPT,
    ExportError,
    filter_messages,
    parse_chat,
    read_export,
    sender_matches,
)
from app.store.entities import FactSource, WhatsappImport
from app.store.models import utcnow
from tests.conftest import hdr, login
from tests.fixtures.whatsapp import ANDROID_CHAT, ANDROID_US_CHAT, IOS_CHAT, android_export, export_zip, ios_export

TASK = {"X-Dev-Task": "vakriti-local-task-token"}


# ---------------------------------------------------------------- parser
def test_android_24h_day_first_multiline_and_media():
    chat = parse_chat(ANDROID_CHAT)
    assert chat.platform == "android" and chat.day_first
    system = [m for m in chat.messages if m.system]
    assert len(system) == 1 and "end-to-end" in system[0].text
    multi = next(m for m in chat.messages if m.text.startswith("My name is"))
    assert multi.sender == "Kavya Raman" and "income is 80000" in multi.text and "12 Lake Road" in multi.text
    photo = next(m for m in chat.messages if m.media and m.media.startswith("IMG-"))
    assert photo.media_kind == "document" and photo.text == "aadhaar card"  # caption on the next line
    voice = next(m for m in chat.messages if m.media and m.media.endswith(".opus"))
    assert voice.media_kind == "voice"
    assert any(m.media_kind == "omitted" for m in chat.messages)
    assert chat.messages[-1].ts.date() == date(2026, 5, 20)  # 20/05 -> 20 May (dd/mm)


def test_ios_12h_with_seconds_and_attached_markers():
    chat = parse_chat(IOS_CHAT)
    assert chat.platform == "ios" and chat.day_first
    kinds = [(m.media_kind, m.ts.hour) for m in chat.messages]
    assert kinds == [(None, 10), ("voice", 10), ("document", 13), (None, 13)]  # 1:05 PM -> 13
    assert chat.messages[0].ts.second == 22
    assert chat.senders == ["Murugan S", "Helper"]


def test_month_first_detected_from_the_whole_file():
    chat = parse_chat(ANDROID_US_CHAT)
    assert not chat.day_first
    assert [m.ts.date() for m in chat.messages] == [date(2026, 5, 12), date(2026, 5, 13)]
    assert chat.messages[0].ts.hour == 22  # 10:15 PM


def test_date_and_sender_filters():
    chat = parse_chat(ANDROID_CHAT)
    kept = filter_messages(chat, date(2026, 5, 12), date(2026, 5, 13), "kavya raman")
    assert kept and all(m.sender == "Kavya Raman" for m in kept)
    assert all(date(2026, 5, 12) <= m.ts.date() <= date(2026, 5, 13) for m in kept)
    assert not any(m.system for m in filter_messages(chat, None, None, None))
    assert sender_matches("+91 98765 43210", "9876543210") and not sender_matches("Kavya", "Ravi")


def test_read_export_rejects_bad_archives():
    import pytest

    with pytest.raises(ExportError):
        read_export(b"not a zip")
    with pytest.raises(ExportError):
        read_export(export_zip("hello there\nno timestamps here\n"))
    exp = read_export(ios_export())
    assert set(exp.media) == {"00000012-AUDIO-2026-05-12-10-16-01.opus", "00000013-PHOTO-2026-05-12-13-05-00.jpg"}


# ---------------------------------------------------------------- API end to end (offline)
async def _client(api, h, name="Kavya Raman", phone="9876500001"):
    r = await api.post("/api/clients", headers=hdr(h), json={"name": name, "phone": phone, "language": "en",
                                                              "district_id": "D-NORTH"})
    assert r.status_code == 200, r.text
    return r.json()


async def _start(api, h, client_id, data, **form):
    body = {"client_id": client_id, "date_from": "2026-05-12", "date_to": "2026-05-13", "consent_confirmed": "true"}
    body.update(form)
    return await api.post("/api/imports/whatsapp", headers=hdr(h), data=body,
                          files={"file": ("export.zip", data, "application/zip")})


async def test_import_end_to_end_offline(api, services):
    h = await login(api, "csc_operator")
    client = await _client(api, h)
    r = await _start(api, h, client["id"], android_export(), sender="Kavya Raman")
    assert r.status_code == 200 and r.json()["status"] == "processing", r.text
    imp = (await api.get(f"/api/imports/{r.json()['id']}", headers=hdr(h))).json()
    assert imp["status"] == "processing"
    await services.worker.run_pending()
    imp = (await api.get(f"/api/imports/{imp['id']}", headers=hdr(h))).json()
    assert imp["status"] == "ready", imp
    assert any("DIC" in n for n in imp["needs"]) and "offline" in imp["summary"]
    by_kind: dict[str, list] = {}
    for it in imp["items"]:
        by_kind.setdefault(it["kind"], []).append(it)
        assert set(it) >= {"id", "kind", "source", "confidence", "applied"} and "_uri" not in it
        assert it["source"]["sender"] in {"Kavya Raman", ""}  # never the operator's messages
    income = [i for i in by_kind["fact"] if i["field"] == "annual_family_income"]
    assert [str(i["value"]) for i in income] == ["80000"]  # 20/05 "1 lakh" is outside the date range
    assert income[0]["source"]["ts"].startswith("2026-05-12T10:16")
    [voice] = by_kind["note"]
    assert OFFLINE_TRANSCRIPT in voice["value"] and voice["transcribed"] is False
    [doc] = by_kind["document"]
    assert doc["doc_type"] == "aadhaar" and doc["source"]["media"] == "IMG-20260512-WA0001.jpg"

    # apply only the income fact + the document to a new DIC case
    res = await api.post(f"/api/imports/{imp['id']}/apply", headers=hdr(h),
                         json={"item_ids": [income[0]["id"], doc["id"]], "scheme": "DIC"})
    assert res.status_code == 200, res.text
    case_id = res.json()["case_id"]
    case = (await api.get(f"/api/cases/{case_id}", headers=hdr(h))).json()
    assert case["client_id"] == client["id"] and case["facts"]["annual_family_income"] == 80000
    assert len(res.json()["documents"]) == 1
    async with services.repo.sessions() as s:
        src = (await s.execute(select(FactSource).where(FactSource.case_id == case_id))).scalars().all()
    assert any(f.field == "annual_family_income" and f.source == "import" for f in src)
    imp = (await api.get(f"/api/imports/{imp['id']}", headers=hdr(h))).json()
    applied = {i["id"] for i in imp["items"] if i["applied"]}
    assert applied == {income[0]["id"], doc["id"]} and imp["case_id"] == case_id

    # a second apply onto the same case (case_id), and an unknown item id
    bad = await api.post(f"/api/imports/{imp['id']}/apply", headers=hdr(h), json={"item_ids": ["nope"]})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "unknown_items"
    ok = await api.post(f"/api/imports/{imp['id']}/apply", headers=hdr(h),
                        json={"item_ids": [voice["id"]], "case_id": case_id})
    assert ok.status_code == 200 and ok.json()["case_id"] == case_id


async def test_import_ios_export_and_scheme_from_need(api, services):
    h = await login(api, "csc_operator")
    client = await _client(api, h, "Murugan S", "9876500002")
    r = await _start(api, h, client["id"], ios_export(), sender="Murugan S")
    await services.worker.run_pending()
    imp = (await api.get(f"/api/imports/{r.json()['id']}", headers=hdr(h))).json()
    assert imp["status"] == "ready"
    needs = [i for i in imp["items"] if i["kind"] == "need"]
    assert [n["value"] for n in needs] == ["DEP"]
    res = await api.post(f"/api/imports/{imp['id']}/apply", headers=hdr(h), json={"item_ids": [needs[0]["id"]]})
    assert res.status_code == 200, res.text
    assert (await api.get(f"/api/cases/{res.json()['case_id']}", headers=hdr(h))).json()["scheme"] == "DEP"


async def test_import_consent_scope_and_bad_input(api, services):
    h = await login(api, "csc_operator")
    client = await _client(api, h)
    r = await _start(api, h, client["id"], android_export(), consent_confirmed="false")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "consent_required"
    r = await _start(api, h, client["id"], b"%PDF-1.4 not a zip")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_a_zip"
    r = await _start(api, h, client["id"], android_export(), date_from="2026-05-14", date_to="2026-05-12")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_date_range"
    r = await _start(api, h, client["id"], android_export())
    assert r.status_code == 200
    imp_id = r.json()["id"]

    # another CSC (other district) and a citizen cannot read or start it
    south = await login(api, "csc_operator", email="op.south@demo.local", csc_id="CSC-S-001")
    assert (await api.get(f"/api/imports/{imp_id}", headers=hdr(south))).status_code == 403
    assert (await _start(api, south, client["id"], android_export())).status_code == 403
    citizen = await login(api, "citizen")
    r = await _start(api, citizen, citizen["_user"]["self_client_id"], android_export())
    assert r.status_code == 403
    # applying before the job has run
    r = await api.post(f"/api/imports/{imp_id}/apply", headers=hdr(h), json={"item_ids": ["x"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "import_not_ready"


async def test_bad_zip_content_fails_the_import(api, services):
    h = await login(api, "csc_operator")
    client = await _client(api, h)
    r = await _start(api, h, client["id"], export_zip("no whatsapp lines at all\n"))
    await services.worker.run_pending()
    imp = (await api.get(f"/api/imports/{r.json()['id']}", headers=hdr(h))).json()
    assert imp["status"] == "failed" and "no WhatsApp messages" in imp["error"]


async def test_retention_sweep_deletes_the_zip_and_media(api, services):
    h = await login(api, "csc_operator")
    client = await _client(api, h)
    r = await _start(api, h, client["id"], android_export(), sender="Kavya Raman")
    await services.worker.run_pending()
    imp_id = r.json()["id"]
    async with services.repo.sessions() as s:
        row = await s.get(WhatsappImport, imp_id)
        uris = [row.uri] + [i["_uri"] for i in row.items if i.get("_uri")]
        row.expires_at = utcnow() - timedelta(minutes=1)
        await s.commit()
    assert len(uris) == 2 and all(services.vault.get(u) for u in uris)
    r = await api.post("/tasks/retention", headers=TASK)
    assert r.json()["wa_imports_purged"] == 1
    async with services.repo.sessions() as s:
        row = await s.get(WhatsappImport, imp_id)
    assert row.uri is None and not any("_uri" in i for i in row.items)
    for u in uris:
        try:
            services.vault.get(u)
            raise AssertionError("file still present")
        except FileNotFoundError:
            pass
    events = await services.repo.subject_events("client", client["id"])
    assert "whatsapp_import_purged" in [e.kind for e in events]
