"""Form contract (CONTRACT.md section 2): titles, names, ids, labels, buttons, page markers, uploads."""

from __future__ import annotations

import re

import httpx
import pytest

from .conftest import JPEG, PDF, PNG, csrf_of, login

CONTRACT = {
    "DHAS": [
        ("Beneficiary Details", [("beneficiary_name", "Patient Name"), ("ration_card_number", "Ration Card No"),
                                 ("district", "District"), ("mobile", "Mobile Number")]),
        ("Treatment Details", [("hospital", "Empanelled Hospital"), ("package", "Procedure / Package"),
                               ("claim_amount", "Claim Amount (Rs)")]),
        ("Upload Documents", [("doc_ration_card", "Ration Card"), ("doc_aadhaar", "Aadhaar"),
                              ("doc_hospital_estimate", "Hospital Estimate"),
                              ("doc_income_certificate", "Income Certificate"),
                              ("doc_affidavit", "Self-Declaration Affidavit")]),
        ("Review", []),
    ],
    "DEP": [
        ("Applicant Details", [("applicant_name", "Applicant Name"), ("date_of_birth", "Date of Birth"),
                               ("gender", "Gender"), ("district", "District"), ("mobile", "Mobile Number")]),
        ("Income and Bank Details", [("annual_family_income", "Annual Family Income (Rs)"),
                                     ("bank_account_number", "Bank Account No"), ("ifsc", "IFSC Code"),
                                     ("other_pension", "Receiving Any Other Pension")]),
        ("Upload Documents", [("doc_aadhaar", "Aadhaar"), ("doc_age_proof", "Age Proof"),
                              ("doc_income_certificate", "Income Certificate"),
                              ("doc_bank_passbook", "Bank Passbook")]),
        ("Review", []),
    ],
    "DIC": [
        ("Applicant Details", [("applicant_name", "Applicant Name"), ("father_or_spouse_name", "Father / Spouse Name"),
                               ("date_of_birth", "Date of Birth"), ("address", "Address"), ("district", "District"),
                               ("mobile", "Mobile Number")]),
        ("Income Details", [("annual_family_income", "Annual Family Income (Rs)"),
                            ("income_source", "Main Source of Income"), ("purpose", "Purpose of Certificate"),
                            ("community", "Community")]),
        ("Upload Documents", [("doc_aadhaar", "Aadhaar"), ("doc_ration_card", "Ration Card"),
                              ("doc_address_proof", "Address Proof"), ("doc_income_proof", "Income Proof")]),
        ("Review", []),
    ],
}

VALID = {
    "DHAS": {1: {"beneficiary_name": "Murugesan K", "ration_card_number": "DSRC12345678", "district": "North District",
                 "mobile": "9000000001"},
             2: {"hospital": "Riverside General Hospital", "package": "Angioplasty", "claim_amount": "85000"}},
    "DEP": {1: {"applicant_name": "Lakshmi Devi", "date_of_birth": "1955-04-12", "gender": "Female",
                "district": "South District", "mobile": "9000000002"},
            2: {"annual_family_income": "60000", "bank_account_number": "123456789012", "ifsc": "demo0001234",
                "other_pension": "no"}},
    "DIC": {1: {"applicant_name": "Arun Kumar", "father_or_spouse_name": "Kumar S", "date_of_birth": "1990-01-01",
                "address": "12 Lake Street, North Town", "district": "North District", "mobile": "9000000001"},
            2: {"annual_family_income": "90000", "income_source": "Agriculture", "purpose": "Scholarship",
                "community": ""}},
}

DRAFT_REF_RE = re.compile(r'<span id="draft-ref">(DRF-[A-Z0-9]{8})</span>')


def files_for(code: str, *, oversize: str | None = None) -> dict[str, tuple[str, bytes, str]]:
    names = [n for n, _ in CONTRACT[code][2][1]]
    out: dict[str, tuple[str, bytes, str]] = {}
    for i, name in enumerate(names):
        content, mime, ext = [(PDF, "application/pdf", "pdf"), (PNG, "image/png", "png"),
                              (JPEG, "image/jpeg", "jpg")][i % 3]
        if name == oversize:
            content = b"%PDF-1.4\n" + b"0" * (200 * 1024)
        out[name] = (f"{name}.{ext}", content, mime)
    return out


def assert_step_markup(html: str, title: str, fields: list[tuple[str, str]], step: int) -> None:
    assert f'<h1 id="page-title">{title}</h1>' in html
    assert 'id="demo-banner"' in html and "DEMO</strong> — not a government website. For testing only." in html
    for name, label in fields:
        assert f'id="f-{name}" name="{name}"' in html, f"missing input {name}"
        assert f'<label for="f-{name}">{label}</label>' in html, f"missing label {label}"
    assert 'id="btn-save-draft"' in html
    if step < 4:
        assert 'id="btn-next"' in html
    if step > 1:
        assert 'id="btn-back"' in html


async def post_step(client: httpx.AsyncClient, code: str, html: str, step: int, data: dict[str, str],
                    *, draft_ref: str | None, action: str = "next",
                    files: dict[str, tuple[str, bytes, str]] | None = None) -> httpx.Response:
    payload = {"csrf_token": csrf_of(html), "step": str(step), "action": action, **data}
    if draft_ref:
        payload["draft_ref"] = draft_ref
    if files:
        return await client.post(f"/services/{code}/apply", data=payload, files=files)
    return await client.post(f"/services/{code}/apply", data=payload)


async def fill_draft(client: httpx.AsyncClient, code: str, *, check_markup: bool = False) -> str:
    """Walk all steps of a service with valid data. Returns the draft ref."""
    r = await client.get(f"/services/{code}/apply")
    assert r.status_code == 200, r.text
    html = r.text
    draft_ref: str | None = None
    for step in (1, 2, 3):
        title, fields = CONTRACT[code][step - 1]
        if check_markup:
            assert_step_markup(html, title, fields, step)
        data = VALID[code].get(step, {})
        files = files_for(code) if step == 3 else None
        r = await post_step(client, code, html, step, data, draft_ref=draft_ref, files=files)
        assert r.status_code == 303, r.text
        r = await client.get(r.headers["location"])
        html = r.text
        m = DRAFT_REF_RE.search(html)
        assert m and 'id="draft-saved"' in html
        draft_ref = m.group(1)
    if check_markup:
        assert_step_markup(html, "Review", [], 4)
        assert 'id="btn-pay"' in html and 'id="btn-submit"' in html
    assert draft_ref
    return draft_ref


@pytest.mark.parametrize("code", ["DHAS", "DEP", "DIC"])
async def test_every_step_matches_contract(client: httpx.AsyncClient, code: str) -> None:
    await login(client)
    ref = await fill_draft(client, code, check_markup=True)
    # every step is reachable again from the draft and renders the exact markup
    for step, (title, fields) in enumerate(CONTRACT[code], start=1):
        r = await client.get(f"/services/{code}/apply?draft={ref}&step={step}")
        assert r.status_code == 200
        assert_step_markup(r.text, title, fields, step)
        assert 'id="draft-saved"' not in r.text  # only after a save


async def test_select_options_match_contract(client: httpx.AsyncClient) -> None:
    await login(client)
    r = await client.get("/services/DHAS/apply")
    for district in ("North District", "South District"):
        assert f'<option value="{district}"' in r.text
    ref = await fill_draft(client, "DHAS")
    r = await client.get(f"/services/DHAS/apply?draft={ref}&step=2")
    for hospital in ("Riverside General Hospital", "Hillview Medical College Hospital", "Lakeside Heart Centre"):
        assert f'<option value="{hospital}"' in r.text
    for package in ("Cardiac CABG", "Angioplasty", "Knee Replacement", "Cataract Surgery", "Dialysis (per cycle)"):
        assert f'<option value="{package}"' in r.text


async def test_save_draft_shows_draft_ref_and_allows_partial(client: httpx.AsyncClient) -> None:
    await login(client)
    r = await client.get("/services/DEP/apply")
    r = await post_step(client, "DEP", r.text, 1, {"applicant_name": "Lakshmi Devi"}, draft_ref=None, action="save")
    assert r.status_code == 303
    page = await client.get(r.headers["location"])
    assert '<h1 id="page-title">Applicant Details</h1>' in page.text
    assert 'id="draft-saved"' in page.text
    m = DRAFT_REF_RE.search(page.text)
    assert m
    assert 'value="Lakshmi Devi"' in page.text
    my = await client.get("/my")
    assert m.group(1) in my.text


async def test_validation_errors_in_form_error(client: httpx.AsyncClient) -> None:
    await login(client)
    r = await client.get("/services/DHAS/apply")
    r = await post_step(client, "DHAS", r.text, 1, {"beneficiary_name": "", "mobile": "12345"}, draft_ref=None)
    assert r.status_code == 422
    assert 'id="form-error"' in r.text
    assert "Patient Name: please fill this in." in r.text
    assert "Mobile Number: enter a 10-digit mobile number" in r.text


async def test_claim_amount_cannot_exceed_package_rate(client: httpx.AsyncClient) -> None:
    await login(client)
    ref = await fill_draft(client, "DHAS")
    page = await client.get(f"/services/DHAS/apply?draft={ref}&step=2")
    r = await post_step(client, "DHAS", page.text, 2, {"hospital": "Riverside General Hospital",
                                                       "package": "Cataract Surgery", "claim_amount": "20000"},
                        draft_ref=ref)
    assert r.status_code == 422
    assert "cannot be more than the package rate of Rs 15000" in r.text


async def test_upload_over_200kb_rejected(client: httpx.AsyncClient) -> None:
    await login(client)
    r = await client.get("/services/DIC/apply")
    html = r.text
    ref = None
    for step in (1, 2):
        r = await post_step(client, "DIC", html, step, VALID["DIC"][step], draft_ref=ref)
        page = await client.get(r.headers["location"])
        html = page.text
        ref = DRAFT_REF_RE.search(html).group(1)  # type: ignore[union-attr]
    r = await post_step(client, "DIC", html, 3, {}, draft_ref=ref, files=files_for("DIC", oversize="doc_aadhaar"))
    assert r.status_code == 422
    assert 'id="form-error"' in r.text
    assert "Aadhaar: the file is larger than 200 KB" in r.text


async def test_upload_wrong_type_rejected(client: httpx.AsyncClient) -> None:
    await login(client)
    ref = await fill_draft(client, "DIC")
    page = await client.get(f"/services/DIC/apply?draft={ref}&step=3")
    r = await post_step(client, "DIC", page.text, 3, {}, draft_ref=ref, action="save",
                        files={"doc_aadhaar": ("a.exe", b"MZ\x90\x00" * 10, "application/pdf")})
    assert r.status_code == 422
    assert "only PDF, JPEG or PNG files are allowed" in r.text


async def test_exactly_200kb_accepted(client: httpx.AsyncClient) -> None:
    await login(client)
    ref = await fill_draft(client, "DIC")
    page = await client.get(f"/services/DIC/apply?draft={ref}&step=3")
    content = b"%PDF-1.4\n" + b"0" * (200 * 1024 - 9)
    assert len(content) == 200 * 1024
    r = await post_step(client, "DIC", page.text, 3, {}, draft_ref=ref, action="save",
                        files={"doc_aadhaar": ("a.pdf", content, "application/pdf")})
    assert r.status_code == 303


async def test_step3_requires_documents(client: httpx.AsyncClient) -> None:
    await login(client)
    r = await client.get("/services/DEP/apply")
    html = r.text
    ref = None
    for step in (1, 2):
        r = await post_step(client, "DEP", html, step, VALID["DEP"][step], draft_ref=ref)
        html = (await client.get(r.headers["location"])).text
        ref = DRAFT_REF_RE.search(html).group(1)  # type: ignore[union-attr]
    r = await post_step(client, "DEP", html, 3, {}, draft_ref=ref)
    assert r.status_code == 422
    assert "Age Proof: please upload this document." in r.text


async def test_back_button_goes_to_previous_step(client: httpx.AsyncClient) -> None:
    await login(client)
    ref = await fill_draft(client, "DHAS")
    page = await client.get(f"/services/DHAS/apply?draft={ref}&step=3")
    r = await post_step(client, "DHAS", page.text, 3, {}, draft_ref=ref, action="back")
    assert r.status_code == 303
    assert r.headers["location"].endswith(f"draft={ref}&step=2")


async def test_other_users_draft_is_not_visible(client: httpx.AsyncClient, app) -> None:  # type: ignore[no-untyped-def]
    await login(client)
    ref = await fill_draft(client, "DIC")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://portal.test") as other:
        await login(other, mobile="9000000002")
        r = await other.get(f"/my/applications/{ref}")
        assert r.status_code == 404
        r = await other.get(f"/services/DIC/apply?draft={ref}&step=1")
        assert r.status_code == 404
