"""Mock TN CMCHIS claim portal.

NOT a real government site. Simulates a multi-step state portal so the Vakriti portal agent
can be tested for resilience. Chaos modes (POST /dev/chaos):
  slow    - random 1-4 s page delay
  rename  - form field ids/names change on every page load (labels stay)
  expire  - session randomly expires mid-flow (redirect to start)
  error   - random HTTP 500 / 503
Dev hooks: /dev/otp/{sid} reveals the "SMS" OTP; /dev/clock/advance moves the status clock.
"""
from __future__ import annotations

import asyncio
import html
import random
import secrets
import time
from dataclasses import dataclass, field

from fastapi import FastAPI, Form, Request
from starlette.datastructures import UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

app = FastAPI(title="Mock TN CMCHIS Portal")


@dataclass
class Chaos:
    modes: set[str] = field(default_factory=set)
    rate: float = 0.25
    seed: int | None = None


@dataclass
class Session:
    sid: str
    data: dict[str, str] = field(default_factory=dict)
    files: dict[str, int] = field(default_factory=dict)
    otp: str | None = None
    otp_attempts: int = 0
    step: int = 1


@dataclass
class Application:
    arn: str
    data: dict[str, str]
    submitted_day: float
    query_resolved: bool = False


chaos = Chaos()
rng = random.Random()
sessions: dict[str, Session] = {}
apps: dict[str, Application] = {}
clock = {"offset_days": 0.0}
stats = {"pages": 0, "errors": 0, "expired": 0, "renamed": 0, "slow": 0}

STEPS = {1: "Beneficiary Details", 2: "Treatment Details", 3: "Upload Documents", 4: "Review & Submit"}
FIELDS = {
    1: [("beneficiary_name", "Patient Name"), ("ration_card_number", "Ration Card (Smart Card) No"),
        ("district", "District"), ("mobile", "Registered Mobile")],
    2: [("hospital", "Empanelled Hospital"), ("package", "Procedure / Package"), ("claim_amount", "Claim Amount (Rs)")],
}
DOCS = [("ration_card", "Ration Card"), ("aadhaar", "Aadhaar"), ("hospital_estimate", "Hospital Estimate"),
        ("income_certificate", "Income Certificate"), ("affidavit", "Self Declaration (optional)")]


def today() -> float:
    return time.time() / 86400 + clock["offset_days"]


def roll(mode: str) -> bool:
    return mode in chaos.modes and rng.random() < chaos.rate


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8"><title>{title} | CMCHIS Portal</title>
<style>body{{font-family:sans-serif;max-width:720px;margin:2rem auto;padding:0 1rem}}label{{display:block;margin-top:.8rem}}
input,select{{width:100%;padding:.4rem}}.banner{{background:#7a1f1f;color:#fff;padding:.6rem}}button{{margin-top:1rem;padding:.5rem 1rem}}
.err{{color:#b00}}</style></head><body><div class="banner">Government of Tamil Nadu · CMCHIS Claims (MOCK – not a real portal)</div>
<h1 id="page-title">{title}</h1>{body}</body></html>""", status_code=status)


async def gate(request: Request) -> HTMLResponse | None:
    stats["pages"] += 1
    if roll("slow"):
        stats["slow"] += 1
        await asyncio.sleep(rng.uniform(1, 4))
    if roll("error"):
        stats["errors"] += 1
        code = rng.choice([500, 503])
        return page("Service Unavailable", f"<p class='err'>Error {code}. Please try again later.</p>", code)
    return None


def get_session(request: Request) -> Session | None:
    sid = request.cookies.get("sid")
    return sessions.get(sid) if sid else None


def field_id(name: str) -> str:
    if "rename" in chaos.modes:
        stats["renamed"] += 1
        return f"f_{secrets.token_hex(3)}"
    return name


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    if err := await gate(request):
        return err
    return page("CMCHIS Claim Portal", '<a id="new-claim" href="/claim/start">New Pre-Authorisation Claim</a> · '
                                       '<a href="/status">Track Application</a>')


@app.get("/claim/start")
async def start(request: Request):
    if err := await gate(request):
        return err
    s = Session(secrets.token_hex(8))
    sessions[s.sid] = s
    resp = RedirectResponse("/claim/step/1", status_code=303)
    resp.set_cookie("sid", s.sid)
    return resp


@app.get("/claim/step/{n}", response_class=HTMLResponse)
async def step_get(request: Request, n: int):
    if err := await gate(request):
        return err
    s = get_session(request)
    if s is None or (n > 1 and roll("expire")):
        stats["expired"] += 1
        if s is not None:
            sessions.pop(s.sid, None)  # expired sessions lose all entered data, like real portals
        return page("Session Expired", '<p class="err" id="session-expired">Your session has expired.</p>'
                                       '<a href="/claim/start">Start again</a>', 440)
    if n == 3:
        inputs = "".join(f'<label for="{(fid := field_id(k))}">{lbl}</label><input type="file" id="{fid}" name="{k}">'
                         for k, lbl in DOCS)
        return page(STEPS[3], f'<form method="post" enctype="multipart/form-data">{inputs}<button type="submit">Next</button></form>')
    if n == 4:
        rows = "".join(f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>" for k, v in s.data.items())
        files = ", ".join(s.files) or "none"
        return page(STEPS[4], f'<table id="review">{rows}</table><p>Documents: {files}</p>'
                              '<form method="post"><label><input type="checkbox" name="declare" id="declare" value="yes"> '
                              'I declare the above is true</label><button type="submit" id="submit-claim">Submit & Send OTP</button></form>')
    inputs = []
    for key, label in FIELDS[n]:
        fid = field_id(key)
        value = html.escape(s.data.get(key, ""))
        # With 'rename', the name attribute also changes; the server maps it back via a hidden manifest.
        inputs.append(f'<label for="{fid}">{label}</label><input id="{fid}" name="{fid}" value="{value}">'
                      f'<input type="hidden" name="__map_{fid}" value="{key}">')
    return page(STEPS[n], f'<form method="post">{"".join(inputs)}<button type="submit">Next</button></form>')


@app.post("/claim/step/{n}", response_class=HTMLResponse)
async def step_post(request: Request, n: int):
    if err := await gate(request):
        return err
    s = get_session(request)
    if s is None:
        return page("Session Expired", '<p class="err" id="session-expired">Your session has expired.</p>', 440)
    form = await request.form()
    if n in FIELDS:
        mapping = {k[6:]: v for k, v in form.items() if k.startswith("__map_")}
        for fid, value in form.items():
            if not fid.startswith("__map_"):
                s.data[str(mapping.get(fid, fid))] = str(value)
        missing = [lbl for k, lbl in FIELDS[n] if not s.data.get(k)]
        if missing:
            return page(STEPS[n], f'<p class="err" id="form-error">Required: {", ".join(missing)}</p>'
                                  f'<a href="/claim/step/{n}">Back</a>', 422)
        if n == 2 and not s.data["claim_amount"].replace(",", "").isdigit():
            return page(STEPS[n], '<p class="err" id="form-error">Claim amount must be numeric</p>', 422)
    elif n == 3:
        for key, value in form.items():
            if isinstance(value, UploadFile) and value.filename:
                content = await value.read()
                if len(content) > 200 * 1024:
                    return page(STEPS[3], f'<p class="err" id="form-error">{key} exceeds 200 KB</p>', 422)
                s.files[key] = len(content)
        if not {"ration_card", "aadhaar", "hospital_estimate"} <= s.files.keys():
            return page(STEPS[3], '<p class="err" id="form-error">Ration Card, Aadhaar and Hospital Estimate are required</p>', 422)
    elif n == 4:
        if form.get("declare") != "yes":
            return page(STEPS[4], '<p class="err" id="form-error">Please accept the declaration</p>', 422)
        s.otp = f"{rng.randint(0, 999999):06d}"
        return RedirectResponse("/claim/otp", status_code=303)
    return RedirectResponse(f"/claim/step/{n + 1}", status_code=303)


@app.get("/claim/otp", response_class=HTMLResponse)
async def otp_get(request: Request):
    s = get_session(request)
    if s is None or s.otp is None:
        return page("Session Expired", '<p class="err" id="session-expired">Your session has expired.</p>', 440)
    masked = "XXXXXX" + s.data.get("mobile", "0000")[-4:]
    return page("Aadhaar OTP Verification", f'<p id="otp-sent">An OTP has been sent to {masked}.</p>'
                                            '<form method="post"><label for="otp">Enter OTP</label><input id="otp" name="otp" maxlength="6">'
                                            '<button type="submit" id="verify-otp">Verify</button></form>')


@app.post("/claim/otp", response_class=HTMLResponse)
async def otp_post(request: Request, otp: str = Form("")):
    s = get_session(request)
    if s is None or s.otp is None:
        return page("Session Expired", '<p class="err" id="session-expired">Your session has expired.</p>', 440)
    if otp.strip() != s.otp:
        s.otp_attempts += 1
        if s.otp_attempts >= 3:
            sessions.pop(s.sid, None)
            return page("OTP Locked", '<p class="err" id="otp-locked">Too many wrong attempts.</p>', 429)
        return page("Aadhaar OTP Verification", '<p class="err" id="otp-error">Invalid OTP. Try again.</p>'
                                                '<form method="post"><label for="otp">Enter OTP</label><input id="otp" name="otp">'
                                                '<button type="submit" id="verify-otp">Verify</button></form>', 401)
    arn = f"TN-CMC-2026-{rng.randint(10000, 99999)}"
    apps[arn] = Application(arn, dict(s.data), today())
    sessions.pop(s.sid, None)
    return page("Application Submitted", f'<p>Your application has been submitted.</p><p>ARN: <strong id="arn">{arn}</strong></p>')


def status_of(a: Application) -> tuple[str, str]:
    days = today() - a.submitted_day
    if days < 3:
        return "submitted", "Received by district office"
    if days < 6:
        return "under_review", "Under medical review"
    if not a.query_resolved:
        return "query_raised", "Query: please upload discharge summary"
    if days < 12:
        return "approved", "Pre-authorisation approved"
    return "paid", "Claim settled to hospital"


@app.get("/status", response_class=HTMLResponse)
async def status_page(request: Request, arn: str = ""):
    if err := await gate(request):
        return err
    a = apps.get(arn)
    if not arn:
        return page("Track Application", '<form><label for="arn">ARN</label><input id="arn" name="arn"><button>Track</button></form>')
    if a is None:
        return page("Track Application", f'<p class="err" id="not-found">No application {html.escape(arn)}</p>', 404)
    code, text = status_of(a)
    return page("Application Status", f'<p>ARN {a.arn}</p><p id="status" data-status="{code}">{text}</p>')


@app.post("/status/{arn}/respond")
async def respond_query(arn: str):
    a = apps.get(arn)
    if a is None:
        return JSONResponse({"error": "not found"}, 404)
    a.query_resolved = True
    return {"ok": True}


# ---- dev / test hooks ------------------------------------------------------
@app.post("/dev/chaos")
async def set_chaos(body: dict):
    chaos.modes = set(body.get("modes", []))
    chaos.rate = float(body.get("rate", 0.25))
    if body.get("seed") is not None:
        rng.seed(body["seed"])
    return {"modes": sorted(chaos.modes), "rate": chaos.rate}


@app.get("/dev/otp/{sid}")
async def reveal_otp(sid: str):
    s = sessions.get(sid)
    return {"otp": s.otp if s else None}


@app.get("/dev/otp-latest")
async def latest_otp():
    pending = [s for s in sessions.values() if s.otp]
    return {"otp": pending[-1].otp if pending else None}


@app.post("/dev/clock/advance")
async def advance(days: float = 7):
    clock["offset_days"] += days
    return {"offset_days": clock["offset_days"]}


@app.get("/dev/stats")
async def get_stats():
    return {**stats, "applications": len(apps)}
