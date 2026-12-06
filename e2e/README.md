# Live end-to-end suite (Backend + Portal)

This suite starts the **Demo portal** and the **Backend API** as real HTTP servers (uvicorn, separate processes) and
drives them over HTTP, SSE and WebSockets the way the apps do. It runs fully offline: no Google credentials, no Gemini,
no Firebase, no WhatsApp/FCM. The Frontend (web) and Mobile apps are not used; their own live checks are
`Frontend/e2e/smoke.py` and `Mobile` (`MOBILE_LIVE_API`).

## Run

```bash
# from anywhere (uv not on PATH: use its full path)
uv run --project "Backend" pytest "e2e"
# or, from the repo root, with the Backend venv
make e2e                      # = Backend/.venv/bin/python -m pytest -q e2e
make e2e E2E_ARGS="-k security -x"
```

Needs `make setup` once: the Backend venv (with Playwright's Chromium: the portal draft agent runs a headless browser)
and the Portal venv (`Portal/.venv`). A full run takes about 15 seconds.

## What the session fixture does (`conftest.py`)

| | |
|---|---|
| Portal | `http://localhost:28090`, `Portal/.venv`, `PORTAL_ENV=local`, dev OTP on screen, chaos off |
| Backend | `http://localhost:28080`, `Backend/.venv`, `VAKRITI_ENV=local`, `VAKRITI_AUTH_MODE=dev`, `VAKRITI_FAKE_LLM=true`, `VAKRITI_SECRETS_BACKEND=env`, `VAKRITI_WORKER_MODE=inline` (jobs such as the portal draft run inside the API process; there is no separate worker) |
| Wiring | `PORTAL_VAKRITI_WEBHOOK_URL=http://localhost:28080/webhooks/portal`, `VAKRITI_PORTAL_BASE_URL=http://localhost:28090` |
| Secrets | A fresh random portal client secret, webhook secret and task token per run, set on both sides (so the wiring itself is tested, not the built-in dev defaults) |
| Data | Fresh SQLite databases, document vault and portal uploads under `$E2E_TMP/run-<timestamp>/` (default: the session scratchpad's `e2e/` folder, else `$TMPDIR/vakriti-e2e`). `portal.log` and `backend.log` are kept there |
| Limits | Per-user API rate limit 300/min (the security test goes past it), undo window 2 s, portal rate limit 2000/min |
| Teardown | Each server runs in its own process group; SIGTERM then SIGKILL at the end of the session (also from `atexit`). A busy port stops the run before anything starts |

Ports can be moved with `E2E_API_PORT` / `E2E_PORTAL_PORT`. On a failing test the tail of both server logs is attached
to the pytest report.

## Scenarios

| File | What it proves |
|---|---|
| `test_01_citizen_dhas.py` | Citizen DHAS claim: dev login, consents, SSE chat (Cardiac CABG, Riverside General Hospital, income 90000, ration card, claim 110000), follow-up question, eligibility card citing rules, generated JPEG/PDF documents (each ≤ 200 KB), step-up, **real OAuth + PKCE link** on the portal (login, dev OTP, consent, code captured from the redirect), approval card, "yes", undo window, the draft job saves the draft on the portal with a headless browser, `draft_saved` card + notification, the citizen submits on the portal (declaration + OTP), ARN, signed webhook, backend `submitted`, portal clock → `under_review` → `query_raised` (notification, WhatsApp simulated) → citizen responds → `approved` → `completed` |
| `test_02_dep_fact_shopping.py` | CSC counter, Demo Elderly Pension: age 55 → ineligible (R-401 cited) → date of birth changed to age 60 → `on_hold_review` (fact_shopping flag) → draft propose 409 `on_hold` → citizen and other-district operator refused, note required → op1 clears the hold → next gate is `no_portal_link` → officer audit: chain valid, `hold_cleared` with the note |
| `test_03_csc_whatsapp_import.py` | op1 creates a client, uploads a WhatsApp export ZIP (chat text + JPEG + PDF + `.opus` voice note) for a date range and one sender; consent/not-a-zip errors; facts outside the range or from another sender are left out; documents and an offline voice-note item; apply → DIC case with facts and documents; portal linked for the client; the assistant shows the DIC approval card (fee and missing documents left for the citizen); officer.north sees the case, the D-SOUTH officer gets 403 |
| `test_04_officer.py` | Velocity flag (new-case velocity, then `/tasks/abuse-scan` with the task header; 401 without), conversation access needs a reason, resolve with `block` → `account_blocked` on every call and on dev login → unblock; policy circular PDF with a rule line → diff → golden → publish → new case pins the new version, an older case keeps v1, a too-strict circular fails its golden cases, admin-only rollback; officer overview/analytics, staff accounts, kill switch |
| `test_05_security.py` | 401 without/with a bad token (HTTP and the WebSocket auth frame, close 4401), cross-user 403/404 (cases, conversations, documents, consents, links, WebSocket 4403), forged portal webhooks (unsigned, dev secret, tampered, zeros) rejected, a delegated portal session can save a draft but cannot submit/pay/open the profile (403) and dies with the revoked grant, a fraud request is refused and flagged `fraud_intent` (plus a `prompt_injection` flag), per-user rate limit 429 (runs last) |

Tests are independent (each creates its own users, clients and cases with unique phone numbers and distinct generated
images, so the duplicate-document and duplicate-beneficiary checks do not cross tests), but they share one pair of
servers per session. The policy test rolls DHAS back to its first version in a `finally`.

## Files

- `conftest.py` – the session fixture (servers, environment, teardown, log capture).
- `e2e_support.py` – `ApiSession` (dev login, SSE chat, consents), `PortalBrowser` (portal login + dev OTP, OAuth
  consent, submit, pay, respond, clock), generated JPEG / PDF / WhatsApp export files, `wait_for` polling.
- `pytest.ini` – makes this folder its own pytest root (300 s per test, no cache directory).

## Known limits

- Offline only: Gemini paths (model extraction, voice-note transcription, vision checks) are exercised through their
  offline fallbacks, never against Gemini.
- App citizens have no district, so their velocity/fraud flags are resolved by the platform admin here (a district
  officer only sees flags that carry a district).
- The suite does not cover live voice (`/ws/voice`, `/ws/ivr`) or the WhatsApp webhook.
