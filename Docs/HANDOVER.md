# Handover: Vakriti 2.0

[← Back to README](../README.md) · [Setup](SETUP.md) · [Deploy](DEPLOY.md) · [Secrets](SECRETS.md) · [Security](SECURITY.md) · [Contract](CONTRACT.md) · [Evals](EVALS.md)

Date: 6 December 2026. Backup of the code before the 2.0 work: `../vakriti-main 2 backup 2026-12-05/`.

This page covers:
- what was built;
- how it was tested;
- how to run it;
- what only you can finish.

---

## 1. What Vakriti 2.0 is

Vakriti is an AI helper for government welfare applications. It has three roles:

| Role | App | What they do |
|---|---|---|
| **Citizen** | Android app (`Mobile/`) | Chats by text or voice. The assistant checks eligibility, collects documents and, after the citizen approves, saves a **draft** in the citizen's portal account. The citizen then reviews it, pays and submits on the portal. Updates arrive by push and WhatsApp. |
| **CSC / e-Sevai operator** | Web app (`Frontend/`) | Everything the citizen can do, for many clients. Can also import a client's WhatsApp chat export (texts, voice notes, photos, PDFs) for chosen dates. |
| **District officer** | Web app (`Frontend/`) | Dashboard and analytics, policy upload (rule diff → tests → publish), users, flags and account blocks, held cases, audit log. |

There is also a fictional government site, **"Demo State e-Services"** (`Portal/`). It offers three services:
- Health insurance claim (DHAS)
- Old-age pension (DEP)
- Income/community certificate (DIC)

**Rules the whole system follows:**
- Fixed rules decide eligibility, not the AI.
- The agent **only ever saves drafts**; a person submits and pays.
- Portal passwords are never stored.
- Every action goes into a tamper-evident audit log.

---

## 2. What was built (by module)

| # | Module | Status | Where |
|---|---|---|---|
| M1 | Env files and secrets templates | Done. Values are empty for you to fill. | `*/.env.example`, `Backend/.env.secrets.local.example`, `Docs/SECRETS.md` |
| M2 | Database tables + Alembic migrations | Done | `Backend/app/store/entities.py`, `Backend/migrations/` |
| M3 | Logins and roles (Firebase in prod, demo login locally), central permission check | Done | `Backend/app/auth/` |
| M4 | Three schemes from YAML, with versioning | Done | `Backend/app/rules/schemes/*_v1.yaml`, `registry.py` |
| M5 | Engine: tool router, safety gate (Guardian), undo, saved checkpoints | Done | `Backend/app/assistant/tools.py`, `guardian/`, `hitl.py` |
| M6 | Chat assistant (text, voice notes, live voice), streaming replies | Done. Works offline with a rule-based stand-in. | `Backend/app/assistant/`, `voice/` |
| M7 | Documents: photo/PDF checks, compression under 200 KB | Done | `Backend/app/docs/` |
| M8 | Demo portal "Demo State e-Services" with OAuth draft-only access | Done | `Portal/` |
| M9 | Portal robot that saves drafts (never submits), background worker | Done | `Backend/app/agents/form_portal.py`, `worker.py` |
| M10 | Status tracking and notifications (push, WhatsApp, in-app) | Done. WhatsApp and push are simulated until configured. | `Backend/app/agents/portal_sync.py`, `notify.py` |
| M11 | WhatsApp chat-export import for CSCs | Done | `Backend/app/imports/`, web "Import WhatsApp" wizard |
| M12 | Officer and admin features, abuse signals | Done | `Backend/app/api/officer.py`, `abuse/`, `policies/` |
| M13 | Web app (CSC + officer), Tamil/English/Hindi | Done | `Frontend/` |
| M14 | Citizen Android app (Expo), Tamil/English/Hindi | Done as source code. Not yet run on a phone. | `Mobile/` |
| M15 | Design system | Done | `Docs/DESIGN.md` |
| M16 | Google Cloud setup and deploy scripts, $300 budget controls | Written. Never run against Google Cloud. | `Backend/infra/`, `firebase.json`, `Docs/DEPLOY.md` |
| M17 | Fraud checks | Done. Covers fact shopping, duplicate person/document, risk score, case hold, refusing fraud requests. | `Backend/app/abuse/` |
| M18 | Security basics | Done. Covers step-up OTP, new-device alerts, blocks, rate limits, signed webhooks, masking, scoped access. | see `Docs/SECURITY.md` |

### Independent review

After the build, two separate reviewers checked the code, one for **security and privacy** and one for **correctness and contract**. They found 28 issues:

| Severity | Found |
|---|---|
| Critical | 2 |
| High | 7 |
| Medium | 13 |
| Low | 6 |

Of the 22 critical, high and medium issues, **21 were fixed**, each with a regression test (`Backend/tests/test_review_fixes.py`). The six low issues were not part of the fix pass (see section 6). The most important fixes:
- **Old prototype "final submit" closed off.** It could no longer be reached on 2.0 cases (critical).
- **Saved draft matches the approved draft.** The draft saved is exactly the one the citizen approved.
- **Holds can't be lost.** A case on hold can only be released by someone clearing it.
- **Citizens don't see fraud reasons.** They see "needs a manual check" instead.
- **Officers can't change citizen cases.** They can now only read, hold or clear a hold.
- **Aadhaar is masked in chat messages** before they are stored.
- **Large PDFs can't freeze the server.**
- **Demo-only endpoints are local-only.** These are the demo clock and the instant commit.
- **No real state or scheme names** remain in the prompts.

The one issue not fixed needs your decision (see section 6).

---

## 3. Test results (re-run 6 December 2026, all passing)

| Package | Command | Result |
|---|---|---|
| Backend | `cd Backend && uv run pytest -q` | **164 passed**; `ruff check` clean |
| Portal | `cd Portal && uv run pytest -q` | **53 passed**; `ruff check` clean |
| Live end-to-end (Backend + Portal as real servers) | `uv run --project Backend pytest e2e -q` | **12 passed** |
| Web app | `cd Frontend && npm run build && npx eslint . && npx vitest run` | Build OK, lint clean, **34 passed** |
| Mobile app | `cd Mobile && npx tsc --noEmit && npx expo lint && npx jest` | Types OK, lint clean, **61 passed** (12 live tests skipped unless a backend is running) |

**What the live end-to-end suite proves:**
1. **Citizen health claim, start to finish.** Chat, documents, step-up OTP, portal link, approve, then the draft is saved on the portal. The citizen submits on the portal and gets an ARN. Status updates follow, including a query, the response and completion.
2. **Pension fact shopping.** After an "ineligible" result, a changed date of birth puts the case on hold. The draft is blocked until a CSC operator clears it, and the audit log shows the clearance.
3. **CSC WhatsApp import.** An import creates a case with facts and documents. Another district's officer can't see it.
4. **Officer.** An abuse flag leads to a block, which leads to "account blocked", then an unblock. A policy goes through upload, diff, golden tests and publish, and new cases use the new version. The admin can roll it back.
5. **Security.**
   - Users can't read each other's cases.
   - Logged-out calls are rejected.
   - Forged portal webhooks are rejected.
   - The assistant's portal session can't submit.
   - Rate limits work.
   - Fraud requests are refused and flagged.

There is also a browser smoke test of the web app, `Frontend/e2e/smoke.py`. It drives the CSC and officer screens in Chromium against the real servers and checks that the browser logs no errors.

---

## 4. How to run it on your computer (no cloud accounts needed)

```bash
cd "vakriti-main 2"
make setup        # installs Backend, Portal, web and mobile dependencies + Chromium
./dev.sh          # starts Portal :8090, Backend :8080, web app :5173
```

Open http://localhost:5173 and use **Demo login**:

| Account | Role |
|---|---|
| `op1@demo.local` | CSC operator (CSC-N-001) |
| `officer.north@demo.local` | District officer (D-NORTH) |
| `admin@demo.local` | Platform admin |
| `+919000000001` | Citizen (mobile app) |

**Demo portal** (http://localhost:8090):
- Login `9000000001`, password `demo1234`.
- The OTP is shown on the page; no SMS is sent.

**Other commands:**
- `make test`: all unit tests.
- `make lint`: all linters.
- `make e2e`: the live end-to-end suite.
- `make help`: everything else.

If `uv` is not on your PATH, add `UV=/path/to/uv` to these commands. Full details are in [SETUP.md](SETUP.md).

**Android app on an emulator:**
1. Install Android Studio.
2. Run `cd Mobile && npm install && npx expo run:android`.

This needs `google-services.json` for real Firebase login (see step 3 in the next section). Without it, use the demo login against your local backend at `10.0.2.2:8080`.

---

## 5. What only you can finish (placeholders the code is ready for)

Do these in order. [DEPLOY.md](DEPLOY.md) has the exact commands.

1. **Google Cloud project.**
   - Enable billing on the $300 credit.
   - Run `PROJECT_ID=<id> Backend/infra/bootstrap.sh`. It creates the APIs, service accounts, KMS keys, buckets, Cloud SQL, empty secrets, the task queue and the budget with alerts at $50 / $150 / $250.
2. **Fill the secrets in Secret Manager.** The list is in [SECRETS.md](SECRETS.md): `db-url`, `portal-client-secret`, `portal-webhook-secret`, the `whatsapp-*` secrets, and so on. Then fill the non-secret values in each `.env` from its `.env.example`:
   - GCP project
   - Firebase project id
   - bucket names
   - KMS key names
3. **Firebase console.**
   - Enable phone login (SMS region: India only) and email/password login with **MFA required for staff**.
   - Turn on App Check: Play Integrity for Android, reCAPTCHA Enterprise for web.
   - Put the web config values in `Frontend/.env`.
   - Download `google-services.json` for the Android app (package `in.demo.vakriti`) and store it as an EAS file secret. Never commit it.
4. **Live Gemini.**
   - Set `VAKRITI_FAKE_LLM=false` and `VAKRITI_USE_VERTEX=true` with your project.
   - Then test chat, voice notes, live voice, document checks, WhatsApp-import extraction and policy reading. **These were only tested offline.**
   - Check whether Gemini Live is available in an Indian region. If not, disclose the data transfer (DPDP).
5. **Deploy** with `Backend/infra/deploy.sh`. It deploys the API, the worker and the demo portal on Cloud Run, runs migrations, sets up the Scheduler jobs, and puts the web app on Firebase Hosting.
6. **Meta WhatsApp Business.**
   - Verify the business.
   - Create the templates `application_status_update` and `application_query_raised`.
   - Fill the `whatsapp-*` secrets.
   - Point the webhook at `/webhooks/whatsapp`.
   - Start this early: approval can take weeks.
7. **Android release.**
   - Create an Expo (EAS) account and a Google Play Console account.
   - Build with `eas build -p android`.
   - Run closed testing: Play requires 12 testers for 14 days for new personal accounts.
   - In the store listing, say "Not affiliated with any government".
8. **Officer agent in Gemini Enterprise (optional).** Deploy with `Backend/infra/agent_engine_deploy.py`, but first see the note on the ADK agent in section 6.
9. **Before any real pilot:**
   - Have a native speaker review the Tamil and Hindi text; the AI wrote it.
   - Complete the OWASP checklist and a penetration test (see [SECURITY.md](SECURITY.md) section 7).
   - Ask a lawyer to review the consent text and the DPDP notices.

---

## 6. Known limitations and open items

**Needs your decision:**
- **Who may change eligibility rules.** Today a district officer can publish a policy that changes a scheme's rules **for the whole state**. The contract allows this, but schemes have no per-district versions. The two options:
  - make rule changes admin-only, or
  - add district-specific scheme versions.

  Tell me which you prefer.

**Not yet tested for real** (no credentials or devices were available):
- Gemini AI paths: transcription, extraction, document vision checks, embeddings. Only the offline stand-ins were tested.
- The Android app on a phone or emulator, including live voice, which is experimental and off by default.
- The `bootstrap.sh` and `deploy.sh` scripts and the Docker images. They were checked by reading and syntax checks only. `shellcheck` was not run.
- Real WhatsApp, FCM push and Twilio.

**Smaller gaps:**
- **Officers can't see flags for app-only citizens.** Citizens who signed up in the app have no district, so their flags are visible only to the platform admin. A fix is to ask for the district at signup.
- **Older chat messages aren't masked.** Messages stored before the masking fix are not masked, and a small data migration should be added.
- **The kill switch only reaches one server.** A budget alert stops live voice only on the server that receives the alert. To stop every server, set `VAKRITI_KILL_SWITCH=true` (`Backend/infra/kill_switch.sh`).
- **Two simultaneous WhatsApp-import applies could race.** The duplicate guard is per server, so if you run more than one API server, two applies at the same moment could both go through.
- **The ADK officer agent is unscoped.** Its tools (`Backend/app/agents/adk_app.py`) don't check which district the caller belongs to. Scope them before registering it in Gemini Enterprise.
- **The portal's OTP limit can be bypassed.** It counts wrong OTPs per code, so asking for a new code resets the count. It should count per user.
- **Demo users and the on-screen OTP stay on in production.** `deploy.sh` keeps them on for the demo, because it's a demo site. Set `PORTAL_SEED_DEMO_USERS=false` and `PORTAL_DEV_OTP=false` for anything public-facing.
- **Task checks are looser if one setting is empty.** In the cloud, if `VAKRITI_TASKS_SA` is empty, task endpoints accept any Google-signed token for the right URL. Always set it; `deploy.sh` does.
- **The portal "chaos" eval is still in the old mode.** It runs in the old final-submit mode (see [EVALS.md](EVALS.md)).
- **The old prototype files are still there.** The rule files `cmchis_tn_v1.yaml` and `pmjay_v1.yaml` remain on disk, along with the old console flow and `Backend/portal-mock/`. They are used only by the old prototype path (cases without a client), behind flags. 2.0 cases can't reach them.

**Housekeeping:**
- **Draft folders under `Portal/uploads/`.** These are local demo files the portal created during test runs (`DRF-…` folders), safe to delete at any time.
- **Not a git repository.** Run `git init` and commit before more changes, so you have history beyond the backup folder.

---

## 7. Where to look next

| Need | Read |
|---|---|
| Every endpoint, field and status | [CONTRACT.md](CONTRACT.md), with phase 2 additions in section 7 |
| Run locally, troubleshoot | [SETUP.md](SETUP.md) |
| Deploy to Google Cloud, costs | [DEPLOY.md](DEPLOY.md) |
| Secrets list | [SECRETS.md](SECRETS.md) |
| Security, fraud, incident runbook | [SECURITY.md](SECURITY.md) |
| Look and feel | [DESIGN.md](DESIGN.md) |
| Tests and evals | [EVALS.md](EVALS.md) |

---

## 8. Cloud setup status (project `project-a0c6757d-c19f-4b31-b4a`, 6 December 2026)

**Done:**
- **`bootstrap.sh` ran successfully.** It turned on the needed Google services and created:
  - service accounts and the image registry (Artifact Registry);
  - KMS keys and 4 storage buckets;
  - Cloud SQL `vakriti-db` (Postgres 16) with databases `vakriti` and `portal`;
  - all Secret Manager secrets;
  - the Cloud Tasks queue;
  - a budget of **₹25,000** with alerts at ₹4,200 / ₹12,500 / ₹21,000.

  Two bugs were fixed in the script on the way: it now enables services in batches of at most 20, and it trims spaces from the storage service-agent name.
- **Firebase is added.** It has a web app and an Android app (`in.demo.vakriti`). Login is configured:
  - phone OTP and email/password are enabled;
  - SMS multi-factor is available;
  - SMS is limited to India;
  - test phones `+919000000001`, `+919000000002`, `+919000000003`, `+919000000010` and `+919000000011` all use code `123456`, so no real SMS is sent.
- **Staff Firebase accounts exist** for `admin@demo.local`, `officer.north@demo.local` and `op1@demo.local`, with role claims.
- **Env files are filled in.** Git ignores the files that hold secrets:

  | File | What it holds |
  |---|---|
  | `Backend/.env` | Settings only |
  | `Backend/.env.secrets.local` | Secrets copied from Secret Manager |
  | `Portal/.env` | Settings plus the matching portal secrets |
  | `Frontend/.env` | Firebase web config |
  | `Mobile/.env` and `Mobile/google-services.json` | Mobile settings and the Android Firebase config |

- **Checked against the real cloud:**
  - Documents and policy PDFs are stored in the encrypted bucket.
  - Portal linking with KMS-encrypted tokens works.
  - Real Firebase sign-in works: the admin signs in, then creates an officer, and the officer signs in and sees the dashboard.
  - The browser smoke test passed 21 of 22 steps.
- **Gemini Live voice works in `asia-south1` (Mumbai)**, so voice data can stay in India. `Backend/.env` uses it.
- **A small code change:** the unit tests no longer read `Backend/.env` (`VAKRITI_ENV_FILE=""` in `tests/conftest.py`). Backend tests: 164 passed. Portal: 53 passed.

**Blocked: Gemini needs billing credit.** Since 6 Dec, Vertex AI answers *"Access requires an eligible paid billing account"*. The Gemini API key route answers *"prepayment credits are depleted"*. Until this is fixed, the app falls back to its offline assistant automatically. To fix it:
1. Open Billing in the Cloud console and check that the billing account linked to this project actually has the $300 / ₹ credit. The account also carries a separate ₹1,000 "Vakriti hackathon" budget.
2. If it is a Free Trial account, click **Activate full account** (upgrade). The remaining credit carries over.
3. Then re-run the smoke test (section 3).

A backup Gemini API key is stored in secret `gemini-api-key` and in `Backend/.env.secrets.local`. It is used only if `VAKRITI_USE_VERTEX=false`.

**Still to do:**
- Run `deploy.sh`, which needs working Gemini first.
- App Check registration (Play Integrity / reCAPTCHA) in the Firebase console.
- Meta WhatsApp.
- Play Console / EAS.

**Switching login mode locally:** `Backend/.env` has `VAKRITI_AUTH_MODE=dev`, which gives the Demo login button. Set it to `firebase` for real Firebase login.
- **Firebase mode needs these first:**
  - Create the first admin once: `cd Backend && uv run python infra/create_admin.py --email admin@demo.local`
  - Make the web app use Firebase login: start it with the Firebase values from `Frontend/.env`. To get the Demo login, start it with `VITE_FIREBASE_API_KEY=` empty.

### Update: real Gemini testing with a free API key (6 December 2026)

**Current setup:**
- `Backend/.env` uses the free Gemini API key from `Backend/.env.secrets.local` (`VAKRITI_USE_VERTEX=false`).
- Flash and Pro are set to `gemini-3.1-flash-lite`, because the free tier allows only 20 requests a day on `gemini-3.8-flash` and none on Pro.
- After billing is fixed, set these back: `VAKRITI_USE_VERTEX=true`, `VAKRITI_FLASH_MODEL=gemini-3.8-flash`, `VAKRITI_PRO_MODEL=gemini-3.1-pro-preview`.

**Real Gemini found three bugs, now fixed and tested (backend: 167 passed):**
1. **The chat assistant dropped Gemini 3 "thought signatures" between tool calls.** Every tool-using chat turn failed and fell back to offline mode. It now sends back the parts it received, unchanged (`app/assistant/agent.py`).
2. **Structured AI output used a schema format that only Vertex AI accepts.** The API-key route now gets a plain JSON Schema (`app/gemini.py`, `structured_config`).
3. **Structured results could come back as a plain dict.** They are now turned back into the typed object. This caused a crash on document upload.

**Browser test with real Gemini:** 21 of 22 steps pass.
- **Chat intake:** most messages got real replies; the rest hit the free key's per-minute limit and used the offline fallback.
- **Document check:** the one failing step. Gemini correctly marks the test's generated placeholder image as "unreadable", while the test expects the offline check's "verified".


### Update: citizen sign-in on the website (6 December 2026)

Citizens can now use the website as well as the Android app, on a phone browser or a computer.

- **Sign in:** the login page has a **Citizen / Centre or office staff** switch.
  - Citizens sign in with their mobile number: an SMS code when Firebase is configured.
  - In demo mode they pick Murugesan K, Lakshmi R or Ravi Kumar (+91 90000 00001/2/3), or type a test number.
- **Citizen area (`/my`):**
  - **Home:** consent on first visit, "Ask the assistant", latest applications, and "How it works".
  - **Applications:** each application shows its next step.
  - **Application page:** the same chat, voice, documents and approval workspace that CSC operators use, with citizen wording. Staff-only items (hold clearing, risk scores, case IDs) are hidden.
  - **Updates** (notifications).
  - **Profile:** language, consent choices and the portal account link.
- **Phone layout:**
  - A bottom tab bar on phones, with a compact language menu.
  - The chat box always fits above the tab bar.
  - The site can be installed to a phone's home screen (web app manifest and icons in `Frontend/public/`).
- **Security:** citizens and staff are kept in separate areas; route rules are in `Frontend/src/auth/guards.ts` and tested. In Firebase mode, sensitive actions such as portal linking re-confirm the citizen's phone by SMS.
- **Fixes along the way:**
  - The chat Send button now has an accessible name on narrow screens.
  - Short pages on phones no longer show a blank area above the content (staff pages too).
  - New pages open at the top.
- **Checks:** 39 frontend tests, the type check, lint and the production build pass. A browser test at phone and desktop sizes signed in a citizen, recorded consent and got a real Gemini reply in Tamil (about 13 s), and the reply was still there after a page reload. Staff who open `/my` are sent back to their own area.
