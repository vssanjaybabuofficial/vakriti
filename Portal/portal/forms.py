"""Service catalogue and form schema (Docs/CONTRACT.md section 2).

Field `name`s, label texts and step titles are a contract with the Vakriti portal agent.
Do not change them without updating CONTRACT.md.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

# The 38 districts the schemes accept; the same list as Vakriti's Backend/app/rules/districts.py (contract section 2).
DISTRICTS = [
    "Ariyalur",
    "Chengalpattu",
    "Chennai",
    "Coimbatore",
    "Cuddalore",
    "Dharmapuri",
    "Dindigul",
    "Erode",
    "Kallakurichi",
    "Kancheepuram",
    "Kanniyakumari",
    "Karur",
    "Krishnagiri",
    "Madurai",
    "Mayiladuthurai",
    "Nagapattinam",
    "Namakkal",
    "Nilgiris",
    "Perambalur",
    "Pudukkottai",
    "Ramanathapuram",
    "Ranipet",
    "Salem",
    "Sivaganga",
    "Tenkasi",
    "Thanjavur",
    "Theni",
    "Thoothukudi",
    "Tiruchirappalli",
    "Tirunelveli",
    "Tirupathur",
    "Tiruppur",
    "Tiruvallur",
    "Tiruvannamalai",
    "Tiruvarur",
    "Vellore",
    "Viluppuram",
    "Virudhunagar",
]
HOSPITALS = ["Riverside General Hospital", "Hillview Medical College Hospital", "Lakeside Heart Centre"]
PACKAGES: dict[str, int] = {
    "Cardiac CABG": 120000,
    "Angioplasty": 90000,
    "Knee Replacement": 80000,
    "Cataract Surgery": 15000,
    "Dialysis (per cycle)": 2500,
}
GENDERS = ["Female", "Male", "Other"]
YES_NO = [("no", "No"), ("yes", "Yes")]

MAX_UPLOAD_BYTES = 200 * 1024
ALLOWED_UPLOADS = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}
ARN_YEAR = "2026"  # fixed by CONTRACT.md section 3: DS-<CODE>-2026-<5 digits>


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    type: str = "text"  # text | tel | number | date | select | textarea | file
    required: bool = True
    options: tuple[tuple[str, str], ...] = ()
    hint: str = ""
    autocomplete: str = ""
    inputmode: str = ""
    maxlength: int = 120
    validator: str = ""  # name | mobile | money | dob | ifsc | account | ration | text


def _opts(values: list[str]) -> tuple[tuple[str, str], ...]:
    return tuple((v, v) for v in values)


@dataclass(frozen=True)
class Step:
    number: int
    title: str
    fields: tuple[Field, ...] = ()
    intro: str = ""

    @property
    def is_upload(self) -> bool:
        return any(f.type == "file" for f in self.fields)


@dataclass(frozen=True)
class Service:
    code: str
    name: str
    kind: str
    fee: int
    department: str
    summary: str
    who_can_apply: tuple[str, ...]
    documents_note: tuple[str, ...]
    final_label: str
    processing_time: str
    steps: tuple[Step, ...] = field(default_factory=tuple)

    def step(self, n: int) -> Step:
        return self.steps[n - 1]

    @property
    def data_fields(self) -> list[Field]:
        return [f for s in self.steps for f in s.fields if f.type != "file"]

    @property
    def doc_fields(self) -> list[Field]:
        return [f for s in self.steps for f in s.fields if f.type == "file"]

    def field(self, name: str) -> Field | None:
        return next((f for s in self.steps for f in s.fields if f.name == name), None)


def _mobile() -> Field:
    return Field(
        "mobile", "Mobile Number", "tel", hint="10 digits, without +91", autocomplete="tel-national",
        inputmode="numeric", maxlength=10, validator="mobile",
    )


def _district() -> Field:
    return Field("district", "District", "select", options=_opts(DISTRICTS))


def _doc(name: str, label: str, required: bool = True, hint: str = "") -> Field:
    return Field(name, label, "file", required=required, hint=hint or "PDF, JPEG or PNG, up to 200 KB")


def _review() -> Step:
    return Step(4, "Review", intro="Check every detail. You can change any section before you pay and submit.")


SERVICES: dict[str, Service] = {
    "DHAS": Service(
        code="DHAS",
        name="Demo Health Assurance Scheme (claim)",
        kind="claim",
        fee=0,
        department="Demo Department of Health Assurance",
        summary="Cashless treatment claim for listed procedures at empanelled hospitals in Demo State.",
        who_can_apply=(
            "Families holding a Demo State ration card",
            "Annual family income of Rs 1,20,000 or less",
            "Treatment at an empanelled hospital, for a listed procedure",
        ),
        documents_note=(
            "Ration Card", "Aadhaar", "Hospital Estimate", "Income Certificate",
            "Self-Declaration Affidavit (optional)",
        ),
        final_label="Claim paid",
        processing_time="About 7 working days",
        steps=(
            Step(1, "Beneficiary Details", (
                Field("beneficiary_name", "Patient Name", hint="As printed on the ration card", autocomplete="name",
                      validator="name"),
                Field("ration_card_number", "Ration Card No", hint="Letters and numbers, 6 to 20 characters",
                      maxlength=20, validator="ration"),
                _district(),
                _mobile(),
            )),
            Step(2, "Treatment Details", (
                Field("hospital", "Empanelled Hospital", "select", options=_opts(HOSPITALS)),
                Field("package", "Procedure / Package", "select", options=_opts(list(PACKAGES))),
                Field("claim_amount", "Claim Amount (Rs)", "number",
                      hint="Whole rupees. Cannot exceed the package rate.",
                      inputmode="numeric", maxlength=9, validator="money"),
            )),
            Step(3, "Upload Documents", (
                _doc("doc_ration_card", "Ration Card"),
                _doc("doc_aadhaar", "Aadhaar"),
                _doc("doc_hospital_estimate", "Hospital Estimate"),
                _doc("doc_income_certificate", "Income Certificate"),
                _doc("doc_affidavit", "Self-Declaration Affidavit", required=False),
            ), intro="Upload a clear scan or photo of each document."),
            _review(),
        ),
    ),
    "DEP": Service(
        code="DEP",
        name="Demo Elderly Pension",
        kind="pension",
        fee=0,
        department="Demo Department of Social Welfare",
        summary="Monthly pension for senior citizens of Demo State with low family income.",
        who_can_apply=(
            "Aged 60 years or above",
            "Annual family income of Rs 1,00,000 or less",
            "Not receiving any other pension",
            "Has a bank account in their own name",
        ),
        documents_note=("Aadhaar", "Age Proof", "Income Certificate", "Bank Passbook"),
        final_label="Pension sanctioned",
        processing_time="About 15 working days",
        steps=(
            Step(1, "Applicant Details", (
                Field("applicant_name", "Applicant Name", autocomplete="name", validator="name"),
                Field("date_of_birth", "Date of Birth", "date", hint="YYYY-MM-DD", maxlength=10, validator="dob"),
                Field("gender", "Gender", "select", options=_opts(GENDERS)),
                _district(),
                _mobile(),
            )),
            Step(2, "Income and Bank Details", (
                Field("annual_family_income", "Annual Family Income (Rs)", "number", inputmode="numeric",
                      maxlength=9, hint="Total income of the family in one year", validator="money"),
                Field("bank_account_number", "Bank Account No", inputmode="numeric", maxlength=18,
                      hint="9 to 18 digits", validator="account"),
                Field("ifsc", "IFSC Code", maxlength=11, hint="11 characters, for example DEMO0001234",
                      validator="ifsc"),
                Field("other_pension", "Receiving Any Other Pension", "select", options=tuple(YES_NO)),
            )),
            Step(3, "Upload Documents", (
                _doc("doc_aadhaar", "Aadhaar"),
                _doc("doc_age_proof", "Age Proof"),
                _doc("doc_income_certificate", "Income Certificate"),
                _doc("doc_bank_passbook", "Bank Passbook", hint="First page showing name and account number"),
            ), intro="Upload a clear scan or photo of each document."),
            _review(),
        ),
    ),
    "DIC": Service(
        code="DIC",
        name="Demo Income & Community Certificate",
        kind="certificate",
        fee=60,
        department="Demo Department of Revenue",
        summary="Certificate of annual family income and community, for education, jobs and welfare schemes.",
        who_can_apply=("Residents of Demo State", "Any age; a parent can apply for a child"),
        documents_note=("Aadhaar", "Ration Card", "Address Proof", "Income Proof"),
        final_label="Certificate issued",
        processing_time="About 7 working days",
        steps=(
            Step(1, "Applicant Details", (
                Field("applicant_name", "Applicant Name", autocomplete="name", validator="name"),
                Field("father_or_spouse_name", "Father / Spouse Name", validator="name"),
                Field("date_of_birth", "Date of Birth", "date", hint="YYYY-MM-DD", maxlength=10, validator="dob"),
                Field("address", "Address", "textarea", maxlength=300, hint="House number, street, village or town",
                      autocomplete="street-address", validator="text"),
                _district(),
                _mobile(),
            )),
            Step(2, "Income Details", (
                Field("annual_family_income", "Annual Family Income (Rs)", "number", inputmode="numeric",
                      maxlength=9, hint="Total income of the family in one year", validator="money"),
                Field("income_source", "Main Source of Income", hint="For example: agriculture, daily wages, salary",
                      validator="text"),
                Field("purpose", "Purpose of Certificate", hint="For example: school admission, scholarship",
                      validator="text"),
                Field("community", "Community", required=False, hint="Optional", validator="text"),
            )),
            Step(3, "Upload Documents", (
                _doc("doc_aadhaar", "Aadhaar"),
                _doc("doc_ration_card", "Ration Card"),
                _doc("doc_address_proof", "Address Proof"),
                _doc("doc_income_proof", "Income Proof"),
            ), intro="Upload a clear scan or photo of each document."),
            _review(),
        ),
    ),
}

QUERY_TEXT = {
    "DHAS": "Please confirm the planned admission date and the treating doctor's name.",
    "DEP": "Please confirm that no family member receives a government pension.",
    "DIC": "Please confirm how many years you have lived at the given address.",
}

_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
_IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_ACCOUNT_RE = re.compile(r"^\d{9,18}$")
_RATION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/\- ]{4,18}[A-Za-z0-9]$")


def _is_name(value: str) -> bool:
    if not 2 <= len(value) <= 100 or not value[0].isalpha():
        return False
    return all(ch.isalpha() or ch in " .'-" or unicodedata.category(ch).startswith("M") for ch in value)


def normalize(f: Field, raw: str) -> str:
    value = (raw or "").strip()
    if f.validator in ("money",):
        value = value.replace(",", "").replace(" ", "")
    if f.validator in ("mobile", "account"):
        value = value.replace(" ", "")
        if f.validator == "mobile" and value.startswith("+91"):
            value = value[3:]
    if f.validator == "ifsc":
        value = value.upper().replace(" ", "")
    if f.type == "select" and value:
        for opt_value, _ in f.options:
            if value.lower() == opt_value.lower():
                return opt_value
    return value


def validate_value(f: Field, value: str, data: dict[str, str]) -> str | None:
    """Return an error message (plain words) or None."""
    if not value:
        return f"{f.label}: please fill this in." if f.required else None
    if len(value) > f.maxlength:
        return f"{f.label}: too long (maximum {f.maxlength} characters)."
    if f.type == "select" and value not in {v for v, _ in f.options}:
        return f"{f.label}: choose one of the options in the list."
    v = f.validator
    if v == "name" and not _is_name(value):
        return f"{f.label}: use letters only (2 to 100 characters)."
    if v == "mobile" and not _MOBILE_RE.match(value):
        return f"{f.label}: enter a 10-digit mobile number starting with 6, 7, 8 or 9."
    if v == "ration" and not _RATION_RE.match(value):
        return f"{f.label}: use 6 to 20 letters or numbers."
    if v == "ifsc" and not _IFSC_RE.match(value):
        return f"{f.label}: enter 11 characters, like DEMO0001234."
    if v == "account" and not _ACCOUNT_RE.match(value):
        return f"{f.label}: enter 9 to 18 digits."
    if v == "money":
        if not value.isdigit():
            return f"{f.label}: enter whole rupees using digits only."
        if f.name == "claim_amount":
            amount = int(value)
            if amount <= 0:
                return f"{f.label}: must be more than 0."
            rate = PACKAGES.get(data.get("package", ""))
            if rate is not None and amount > rate:
                return f"{f.label}: cannot be more than the package rate of Rs {rate}."
    if v == "dob":
        try:
            dob = date.fromisoformat(value)
        except ValueError:
            return f"{f.label}: use the format YYYY-MM-DD."
        if dob >= date.today() or dob.year < 1900:
            return f"{f.label}: enter a real date in the past."
    return None


def missing_items(service: Service, data: dict[str, str], files: dict[str, object]) -> list[tuple[int, str]]:
    """Everything still needed before payment/submission: [(step_number, label)]."""
    out: list[tuple[int, str]] = []
    for step in service.steps:
        for f in step.fields:
            if f.type == "file":
                if f.required and f.name not in files:
                    out.append((step.number, f.label))
            elif validate_value(f, data.get(f.name, ""), data):
                out.append((step.number, f.label))
    return out


def sniff_upload(content: bytes) -> str | None:
    """Return the canonical MIME type from magic bytes, or None if not PDF/JPEG/PNG."""
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None
