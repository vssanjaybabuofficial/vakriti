# Tests and evals

[← Back to README](../README.md) · [Setup](SETUP.md) · [Deploy](DEPLOY.md) · [Contract](CONTRACT.md)

Everything here runs **offline**: no Google account, no Gemini key, no WhatsApp. The assistant uses `VAKRITI_FAKE_LLM=true`, logins use dev auth, and WhatsApp and push are simulated. The only exception is the voice eval, which needs real Gemini.

## Quick reference

Run from the repository root (`make setup` first):

```bash
make test           # unit and integration tests in all four packages
make lint           # ruff (Backend, Portal), eslint (web), expo lint + tsc (mobile)
make build-web      # production build of the web app
make mobile-verify  # mobile: tsc + lint + jest + Android bundle export
make check-scripts  # bash -n (and shellcheck, if installed) on every shell script
```

## Unit and integration tests

Counts from the latest local run (6 Dec 2026).

| Package | Command | Result | What it covers |
|---|---|---|---|
| Backend | `cd Backend && uv run pytest -q` | **110 passed** (~60 s) | Auth role matrix and ID probing, assistant flow over SSE, drafts and undo, Guardian, documents and PDF compression, fraud checks (fact shopping, duplicate documents, holds), WhatsApp import, portal client (OAuth + PKCE, refresh rotation), form-filling against the in-process portal, portal resilience, scheme YAML contract, rules, IVR, Alembic drift, a full end-to-end case flow |
| Portal | `cd Portal && uv run pytest -q` | **52 passed** (~12 s) | Contract (form labels, statuses, ARN), full citizen flow, login + OTP lockouts, OAuth2 + PKCE, delegated sessions, webhooks (HMAC, retries), CSRF, cookies, CSP and noindex headers, rate limits, chaos modes, "no real state names" |
| Web | `cd Frontend && npm test` | **32 passed** (5 files) | SSE parser, role guards, case events, translation parity (ta/en/hi), API contract |
| Mobile | `cd Mobile && npm test -- --ci` | **61 passed, 12 skipped** (7 suites + 1 skipped) | API contract (unit), SSE, offline queue, cards, i18n, worst-case data. The 12 skipped tests are the live contract suite below |

The backend suite starts its own in-process portal, so nothing needs to be running.

Static checks:

| Package | Command |
|---|---|
| Backend | `cd Backend && uv run ruff check .` |
| Portal | `cd Portal && uv run ruff check .` |
| Web | `cd Frontend && npm run lint && npm run build` |
| Mobile | `cd Mobile && npm run typecheck && npm run lint` |

## Live tests (real servers on your computer)

These start or talk to the real apps over HTTP, still offline.

| Suite | How to run | Needs |
|---|---|---|
| **Cross-app e2e** (`e2e/`) | `make e2e` (extra options: `make e2e E2E_ARGS="..."`) | `make setup`. Runs with the Backend virtualenv (`Backend/.venv/bin/python`): `e2e/run.py` if the suite has one, otherwise pytest on `e2e/`. The suite itself says which servers and ports it uses |
| **Web smoke** (`Frontend/e2e/smoke.py`) | `make dev` in one terminal, then `make web-smoke` | Headless Chromium (installed by `make setup`). Logs in as a CSC operator, adds a client, links the portal, files a draft, approves it, then checks the officer pages. Change the URLs with `SMOKE_ARGS="--web ... --api ... --portal ..."` |
| **Mobile live contract** (`Mobile/src/__tests__/contract.live.test.ts`) | `make dev` (or just the API), then `make mobile-live` | A running backend at `MOBILE_LIVE_API` (default `http://localhost:8080`). Checks that the real API answers in the shapes the app expects |

If a port is busy, start the apps on other ports, for example `PORTAL_PORT=38090 API_PORT=38080 WEB_PORT=35173 ./dev.sh`, and pass the same URLs to the suite.

## Evals

| Eval | Run | Status |
|---|---|---|
| **Voice in noise** (`Backend/evals/voice_eval.py`): golden Tamil / Hinglish utterances mixed with crowd babble at clean, 20, 10, 5 and 0 dB SNR, streamed through the production Live config. Reports entity accuracy, fallback rate and first-audio latency | `cd Backend && make voice-eval` | Needs real Gemini (Vertex AI credentials). Not run offline |
| **Portal chaos** (`Backend/evals/portal_chaos_eval.py`): many portal runs with slow pages, renamed fields, expired sessions and HTTP 5xx | `cd Backend && make portal-mock` then `make portal-eval` | **Legacy. Needs draft-mode adaptation.** It still drives the old CMCHIS mock portal (`Backend/portal-mock`) and the old final-submit agent. Vakriti 2.0 only saves drafts on the Demo State portal. The target for the adapted eval is a draft-save success rate of 95% or more. Until then, draft-mode resilience is covered by `Backend/tests/test_portal_resilience.py` and `test_form_portal.py` |

For stronger voice evidence, put real counter recordings in `Backend/evals/audio/human/<id>.wav` and real crowd sound in `Backend/evals/noise/`.

## Manual checks before a release

From the plan, done by a person on a real device or browser:

1. **Citizen (Android emulator):** phone login, chat in Tamil, eligible result with a rule ID, upload a photo, approve the card, link the portal, see the draft on the portal, pay ₹0 and submit, get an ARN, get a push "Submitted, ARN …", skip 7 days and get a status update.
2. **CSC operator (web):** import a sample WhatsApp export with a voice note and a PDF for a date range, review the facts, apply them, and the draft is saved.
3. **District officer (web):** upload a policy PDF, review the rule changes, publish; trigger an abuse flag, block the account, and the app refuses its requests.
4. **Cost:** after a day of testing, the Billing report is under budget, and a test budget alert turns on the kill switch.

## Targets

From our unit model, to be checked in a pilot.

| Metric | Manual today | With Vakriti |
|---|---|---|
| Operator time per application | 30–45 min | ~8 min |
| Applications per operator per day | ~5 | ~25 |
| Document / format rejections | High, found late | Caught before the draft is saved |
| Cases followed up | Rarely | 100% tracked |
| First audio latency (live voice) | — | < 1 s |
