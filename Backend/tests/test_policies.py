"""M12 policies: upload PDF -> job (pypdfium2 text, offline rule lines) -> diff vs the active scheme_version ->
golden tests -> publish (new active version, policy_chunks) -> a new case pins it; admin-only rollback."""
import io

import pikepdf
from pikepdf import Array, Dictionary, Name
from sqlalchemy import select

from app.policies.golden import run_golden
from app.policies.service import parse_rule_lines
from app.store.entities import PolicyChunk
from tests.conftest import hdr, login


def make_pdf(lines: list[str]) -> bytes:
    """A one-page text PDF (Helvetica), built in code."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    ops = ["BT", "/F1 11 Tf", "14 TL", "50 780 Td"]
    for ln in lines:
        ops.append("(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*")
    ops.append("ET")
    page = Dictionary(Type=Name.Page, MediaBox=Array([0, 0, 595, 842]),
                      Contents=pikepdf.Stream(pdf, "\n".join(ops).encode("latin-1")),
                      Resources=Dictionary(Font=Dictionary(F1=font)))
    pdf.pages.append(pikepdf.Page(page))
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


RAISE = ["Demo State circular 7/2026: income certificates", "",
         "Families earning up to Rs 3,00,000 a year can now get the certificate.",
         "R-506: annual_family_income lte 300000"]
TOO_STRICT = ["Demo State circular 8/2026", "", "R-506: annual_family_income lte 50000"]


async def _upload(api, h, lines, scheme="DIC", title="Circular"):
    data = {"title": title, **({"scheme_code": scheme} if scheme else {})}
    return await api.post("/api/officer/policies", headers=hdr(h), data=data,
                          files={"file": ("circular.pdf", make_pdf(lines), "application/pdf")})


def test_rule_lines_and_golden_runner():
    assert parse_rule_lines("x\nR-402: annual_family_income <= 120000\nR-406: remove\nR-1 nonsense") == [
        {"rule_id": "R-402", "field": "annual_family_income", "op": "lte", "value": 120000, "remove": False},
        {"rule_id": "R-406", "remove": True}]
    from app.rules.registry import yaml_bodies

    for code in ("DHAS", "DEP", "DIC"):
        res = run_golden(code, yaml_bodies()[code])
        assert res["failed"] == 0 and res["passed"] >= 3, (code, res)


async def test_policy_upload_diff_golden_publish_and_pin(api, services):
    off = await login(api, "district_officer")
    op = await login(api, "csc_operator")
    admin = await login(api, "platform_admin")
    client = (await api.post("/api/clients", headers=hdr(op), json={"name": "Before", "language": "en",
                                                                     "district_id": "D-NORTH"})).json()
    before = (await api.post("/api/cases", headers=hdr(op), json={"client_id": client["id"], "scheme": "DIC"})).json()
    assert before["scheme_version"] == "dic_v1"

    r = await _upload(api, op, RAISE)
    assert r.status_code == 403  # CSC operators cannot upload policies
    bad = await api.post("/api/officer/policies", headers=hdr(off), data={"title": "x"},
                         files={"file": ("a.pdf", b"hello", "application/pdf")})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "not_a_pdf"
    r = await _upload(api, off, RAISE)
    assert r.status_code == 200 and r.json()["status"] == "processing", r.text
    pid = r.json()["id"]
    await services.worker.run_pending()
    pol = (await api.get(f"/api/officer/policies/{pid}", headers=hdr(off))).json()
    assert pol["status"] == "ready" and pol["proposed_version"] == "dic_v2"
    assert "3,00,000" in pol["summary"] and "R-506" not in pol["summary"]
    assert pol["rules_diff"] == [{"op": "add", "rule_id": "R-506", "before": None, "after": pol["rules_diff"][0]["after"]}]
    assert pol["rules_diff"][0]["after"]["value"] == 300000
    assert pol["golden"]["failed"] == 0 and pol["golden"]["passed"] >= 3
    assert [p["id"] for p in (await api.get("/api/officer/policies", headers=hdr(off))).json()] == [pid]
    south = await login(api, "district_officer", email="officer.south@demo.local", district_id="D-SOUTH")
    assert (await api.get(f"/api/officer/policies/{pid}", headers=hdr(south))).status_code == 403
    assert (await api.post(f"/api/officer/policies/{pid}/publish", headers=hdr(south))).status_code == 403

    r = await api.post(f"/api/officer/policies/{pid}/publish", headers=hdr(off))
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    schemes = {s["code"]: s for s in (await api.get("/api/officer/schemes", headers=hdr(off))).json()}
    assert schemes["DIC"]["active_version"] == "dic_v2"
    assert [v["version"] for v in schemes["DIC"]["versions"]] == ["dic_v1", "dic_v2"]
    new = (await api.post("/api/cases", headers=hdr(op), json={"client_id": client["id"], "scheme": "DIC"})).json()
    assert new["scheme_version"] == "dic_v2"
    old = (await api.get(f"/api/cases/{before['id']}", headers=hdr(op))).json()
    assert old["scheme_version"] == "dic_v1"  # a case in progress keeps the version it started with
    async with services.repo.sessions() as s:
        chunks = (await s.execute(select(PolicyChunk).where(PolicyChunk.policy_id == pid))).scalars().all()
    assert chunks and chunks[0].scheme_code == "DIC"
    hits = await services.policies.search("income limit certificate", "DIC")
    assert hits and hits[0]["policy_id"] == pid  # keyword fallback (no embeddings offline)
    again = await api.post(f"/api/officer/policies/{pid}/publish", headers=hdr(off))
    assert again.status_code == 409

    # admin-only rollback
    r = await api.post("/api/admin/schemes/DIC/rollback", headers=hdr(off), json={"version": "dic_v1"})
    assert r.status_code == 403
    r = await api.post("/api/admin/schemes/DIC/rollback", headers=hdr(admin), json={"version": "dic_v9"})
    assert r.status_code == 404
    r = await api.post("/api/admin/schemes/DIC/rollback", headers=hdr(admin), json={"version": "dic_v1"})
    assert r.status_code == 200 and r.json()["active_version"] == "dic_v1"
    newest = (await api.post("/api/cases", headers=hdr(op), json={"client_id": client["id"], "scheme": "DIC"})).json()
    assert newest["scheme_version"] == "dic_v1"
    kinds = [e.kind for e in await services.repo.subject_events("scheme", "DIC")]
    assert kinds.count("scheme_version_activated") == 2 and "scheme_rolled_back" in kinds
    assert [e.kind for e in await services.repo.subject_events("policy", pid)] == [
        "policy_uploaded", "policy_ready", "policy_published"]


async def test_failing_golden_blocks_publish_and_summary_only_policy(api, services):
    off = await login(api, "district_officer")
    pid = (await _upload(api, off, TOO_STRICT)).json()["id"]
    await services.worker.run_pending()
    pol = (await api.get(f"/api/officer/policies/{pid}", headers=hdr(off))).json()
    assert pol["status"] == "ready" and pol["golden"]["failed"] >= 1
    failed = [d for d in pol["golden"]["details"] if not d["passed"]]
    assert failed and "expected eligible" in failed[0]["message"]
    r = await api.post(f"/api/officer/policies/{pid}/publish", headers=hdr(off))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "golden_failed"
    assert services.registry.active("DIC").version == "dic_v1"

    # no scheme: a plain-language summary for grounded answers, no rule change
    pid2 = (await _upload(api, off, ["Counters close at 5 pm on Saturdays.", "", "Bring originals."],
                          scheme=None, title="Counter hours")).json()["id"]
    await services.worker.run_pending()
    pol2 = (await api.get(f"/api/officer/policies/{pid2}", headers=hdr(off))).json()
    assert pol2["status"] == "ready" and pol2["rules_diff"] == [] and pol2["proposed_version"] is None
    r = await api.post(f"/api/officer/policies/{pid2}/publish", headers=hdr(off))
    assert r.status_code == 200 and r.json()["status"] == "published"
    assert services.registry.active("DIC").version == "dic_v1"


async def test_unreadable_pdf_fails_the_job(api, services):
    off = await login(api, "district_officer")
    r = await api.post("/api/officer/policies", headers=hdr(off), data={"title": "Broken"},
                       files={"file": ("b.pdf", b"%PDF-1.4\n%garbage only", "application/pdf")})
    await services.worker.run_pending()
    pol = (await api.get(f"/api/officer/policies/{r.json()['id']}", headers=hdr(off))).json()
    assert pol["status"] == "failed" and pol["summary"]
