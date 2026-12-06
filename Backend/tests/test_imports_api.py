"""M11 wiring: the WhatsApp export import API is mounted, its job is registered with the worker, and the abuse
signals service is bound (so POST /api/cases raises velocity flags)."""
import io
import zipfile

from PIL import Image
from sqlalchemy import select

from app.store.entities import Flag
from tests.conftest import hdr, login


def _export_zip() -> bytes:
    img = io.BytesIO()
    Image.new("RGB", (300, 200), (180, 170, 160)).save(img, "JPEG")
    chat = ("12/05/26, 10:15 - Kavya: I need an income certificate. My name is Kavya Raman\n"
            "12/05/26, 10:16 - Kavya: income is 80000\n"
            "12/05/26, 10:17 - Kavya: IMG-20260512-WA0001.jpg (file attached)\naadhaar\n"
            "12/06/26, 09:00 - Kavya: outside the date range, income is 1 lakh\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("WhatsApp Chat with Kavya.txt", chat)
        zf.writestr("IMG-20260512-WA0001.jpg", img.getvalue())
    return buf.getvalue()


async def test_whatsapp_import_api_is_mounted_and_runs(api, services):
    h = await login(api, "csc_operator")
    client = (await api.post("/api/clients", headers=hdr(h), json={"name": "Kavya Raman", "phone": "9876500001",
                                                                    "language": "en", "district_id": "D-NORTH"})).json()
    r = await api.post("/api/imports/whatsapp", headers=hdr(h),
                       data={"client_id": client["id"], "date_from": "2026-05-12", "date_to": "2026-05-12",
                             "consent_confirmed": "true"},
                       files={"file": ("export.zip", _export_zip(), "application/zip")})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "processing"
    assert await services.worker.run_pending()  # the wa_import job has a handler (manual worker mode)
    imp = (await api.get(f"/api/imports/{r.json()['id']}", headers=hdr(h))).json()
    assert imp["status"] == "ready", imp
    kinds = {i["kind"] for i in imp["items"]}
    assert {"need", "fact", "document"} <= kinds
    income = [i for i in imp["items"] if i["kind"] == "fact" and i["field"] == "annual_family_income"]
    assert [str(i["value"]) for i in income] == ["80000"]  # the out-of-range message is filtered out
    res = await api.post(f"/api/imports/{imp['id']}/apply", headers=hdr(h),
                         json={"item_ids": [i["id"] for i in imp["items"]], "scheme": "DIC"})
    assert res.status_code == 200, res.text
    case = (await api.get(f"/api/cases/{res.json()['case_id']}", headers=hdr(h))).json()
    assert case["scheme"] == "DIC" and case["facts"]["annual_family_income"] == 80000
    assert len(res.json()["documents"]) == 1


async def test_abuse_signals_bound_case_velocity_flag(api, services, monkeypatch):
    assert services.abuse is not None
    monkeypatch.setattr(services.abuse.s, "abuse_cases_per_account_day", 2)
    h = await login(api, "citizen")
    for _ in range(3):
        r = await api.post("/api/cases", headers=hdr(h), json={"scheme": "DIC"})
        assert r.status_code == 200, r.text
    async with services.repo.sessions() as s:
        flags = (await s.execute(select(Flag).where(Flag.kind == "velocity_account"))).scalars().all()
    assert len(flags) == 1 and flags[0].user_id == h["_user"]["id"]
