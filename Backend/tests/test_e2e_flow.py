"""End-to-end case flow with real rules, Guardian, HITL, Playwright portal agent and tracker.
Only Gemini calls (intake extraction, vision, drafting) are stubbed so this runs offline."""
import asyncio
import io

import httpx
from PIL import Image

from app.agents import documents as doc_agent
from app.agents import intake
from app.agents.portal import CmchisPortalAgent
from app.agents.supervisor import Supervisor
from app.agents.tracking import Tracker
from app.config import Settings
from app.docs.vault import Vault
from app.events import bus
from app.guardian.guardian import Guardian
from app.hitl import HitlKind, HitlManager
from tests.test_portal_resilience import portal_url  # noqa: F401  (fixture)


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(buf, format="JPEG")
    return buf.getvalue()


async def _wait_hitl(h: HitlManager, case_id: str, kind: HitlKind, timeout=20.0):
    for _ in range(int(timeout / 0.05)):
        for r in h.pending(case_id):
            if r.kind == kind:
                return r
        await asyncio.sleep(0.05)
    raise AssertionError(f"no {kind} checkpoint opened")


async def test_full_case(repo, tmp_path, monkeypatch, portal_url):  # noqa: F811
    settings = Settings(use_vertex=False, portal_base_url=portal_url, undo_window_seconds=0.2)
    async with httpx.AsyncClient() as http:
        await http.post(f"{portal_url}/dev/chaos", json={"modes": ["rename"], "rate": 0.3, "seed": 1})

    # --- stub Gemini -------------------------------------------------------
    async def fake_extract(transcript, known, feedback=None, context=""):
        f = intake.FieldValue
        amount = "120000" if "illa" in transcript.lower() else "110000"
        return intake.IntakeResult(language="ta-en", intent="CMCHIS claim", scheme_hint="CMCHIS", fields=[
            f(name="beneficiary_name", value="Murugesan", confidence=0.9),
            f(name="state", value="TN", confidence=0.95),
            f(name="ration_card_number", value="333012345678", confidence=0.9),
            f(name="annual_family_income", value="90000", confidence=0.85),
            f(name="hospital", value="Rajiv Gandhi GH", confidence=0.9),
            f(name="package", value="Cardiac CABG", confidence=0.85),
            f(name="claim_amount", value=amount, confidence=0.9),
            f(name="phone", value="9876543210", confidence=0.4),  # low confidence -> ask again
        ])

    names = {"ration_card": "Murugan", "aadhaar": "Murugesan", "hospital_estimate": "S. Murugesan",
             "income_certificate": "Murugesan"}

    async def fake_inspect(image, mime, expected, feedback, context=""):
        return doc_agent.DocInspection(doc_type=expected, holder_name=names[expected], confidence=0.9)

    async def fake_affidavit(*a, **k):
        return "I declare Murugan and Murugesan are the same person. [SIGNATURE] [DATE] [PLACE]"

    monkeypatch.setattr(intake, "extract", fake_extract)
    monkeypatch.setattr(doc_agent, "inspect", fake_inspect)
    monkeypatch.setattr(doc_agent, "draft_affidavit", fake_affidavit)

    # --- wire services -----------------------------------------------------
    hitl = HitlManager()
    vault = Vault(bucket="", local_dir=str(tmp_path / "vault"))
    portal = CmchisPortalAgent(portal_url, vault, use_vision_heal=False)
    guardian = Guardian(repo, settings.undo_window_seconds)
    tracker = Tracker(repo, portal, hitl, settings)
    sup = Supervisor(repo, guardian, hitl, vault, settings, portal, tracker)
    notes: list[str] = []

    async def note(msg):
        notes.append(msg)

    case = await repo.create_case()
    cid = case.id
    sup.attach_notifier(cid, note)
    events = bus.subscribe(cid)

    # 1-2. consent + understand
    await sup.record_consent(cid, "ta-en")
    r = await sup.extract_case_entities(cid, "Citizen: En appa-ku heart operation... claim 1,10,000")
    assert r["facts"]["beneficiary_name"] == "Murugesan" and r["ask_again"] == ["phone"]

    # 3. eligibility (explanation falls back to template offline)
    r = await sup.check_eligibility(cid)
    assert r["outcome"] == "eligible" and r["scheme"] == "CMCHIS" and "R-114" in r["cited_rules"]

    # 4. documents: ration card says "Murugan" -> mismatch -> affidavit HITL
    for d in names:
        out = await sup.add_document(cid, _jpeg(), "image/jpeg", d)
        assert out["status"] == "verified"
    r = await sup.verify_documents(cid)
    assert r["name_mismatches"] and r["name_mismatches"][0]["doc_type"] == "ration_card"
    req = await _wait_hitl(hitl, cid, HitlKind.AFFIDAVIT)
    hitl.resolve(req.id, {"approved": True})
    for _ in range(100):
        if any("approved the affidavit" in n for n in notes):
            break
        await asyncio.sleep(0.05)

    # 5. read-back, spoken correction ("Illa, 1,20,000"), confirm
    rb = await sup.read_back(cid)
    assert "₹1,10,000" in rb["readback"]
    rb2 = await sup.confirm_read_back(cid, rb["proposal_id"], False, {"claim_amount": 120000})
    assert "₹1,20,000" in rb2["readback"] and "Murugesan" not in rb2["readback"]
    done = await sup.confirm_read_back(cid, rb2["proposal_id"], True)
    assert done["state"] == "undo_window"

    # 6. submit: portal agent pauses for OTP -> operator types it
    req = await _wait_hitl(hitl, cid, HitlKind.OTP, timeout=30)
    async with httpx.AsyncClient() as http:
        otp = (await http.get(f"{portal_url}/dev/otp-latest")).json()["otp"]
    hitl.resolve(req.id, {"otp": otp})
    for _ in range(200):
        c = await repo.get_case(cid)
        if c.arn and any(c.arn in n for n in notes):  # the ARN note follows the DB write by one audit append
            break
        await asyncio.sleep(0.1)
    assert c.arn.startswith("TN-CMC-2026-") and c.status == "submitted"
    assert any(c.arn in n for n in notes)

    # 7. track: skip ahead 7 days -> query raised -> WhatsApp follow-up
    results = await tracker.skip_ahead(7)
    assert results and results[0]["status"] == "query_raised" and "whatsapp_query" in results[0]["actions"]

    assert await repo.verify_chain(cid)
    kinds = [e.kind for e in await repo.events(cid)]
    for k in ["consent_recorded", "eligibility_decided", "affidavit_approved", "readback_corrected",
              "write_committed", "otp_entered", "application_submitted", "status_checked"]:
        assert k in kinds, k
    otp_ev = next(e for e in await repo.events(cid) if e.kind == "otp_entered")
    assert otp_ev.payload["otp"] == "******"
    seen = set()
    while not events.empty():
        seen.add(events.get_nowait()["type"])
    assert {"case_card", "tool_call", "readback", "undo_window", "hitl_open", "whatsapp_out"} <= seen


async def test_extraction_outage_is_reported_not_silent(repo, tmp_path, monkeypatch):
    settings = Settings(use_vertex=False, undo_window_seconds=0.2, harness_backoff_seconds=0.01)

    async def down(*a, **k):
        raise RuntimeError("403 PERMISSION_DENIED")

    monkeypatch.setattr(intake, "extract", down)
    hitl = HitlManager()
    vault = Vault(bucket="", local_dir=str(tmp_path / "vault"))
    sup = Supervisor(repo, Guardian(repo, 0.2), hitl, vault, settings, None, None)  # type: ignore[arg-type]
    case = await repo.create_case()
    r = await sup.extract_case_entities(case.id, "Citizen: appa peru Murugesan")
    assert r["error"] == "extraction unavailable" and "operator" in r["instruction"]
    assert "extraction_failed" in [e.kind for e in await repo.events(case.id)]


async def test_vision_outage_is_not_blamed_on_the_photo(repo, tmp_path, monkeypatch):
    settings = Settings(use_vertex=False, undo_window_seconds=0.2, harness_backoff_seconds=0.01)

    async def down(*a, **k):
        raise RuntimeError("403 PERMISSION_DENIED")

    monkeypatch.setattr(doc_agent, "inspect", down)
    vault = Vault(bucket="", local_dir=str(tmp_path / "vault"))
    sup = Supervisor(repo, Guardian(repo, 0.2), HitlManager(), vault, settings, None, None)  # type: ignore[arg-type]
    case = await repo.create_case()
    out = await sup.add_document(case.id, _jpeg(), "image/jpeg", "aadhaar")
    assert out["status"] == "check_unavailable" and len(out["issues"]) == 1  # retries deduplicated
    r = await sup.verify_documents(case.id)
    assert "Do not ask for new photos" in r["instruction"]
