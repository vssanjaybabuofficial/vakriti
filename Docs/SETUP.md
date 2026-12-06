# 🛠️ Setup and local development

[← Back to README](../README.md) · [Evals](EVALS.md) · [Deploy](DEPLOY.md) · [Secrets](SECRETS.md) · [Contract](CONTRACT.md)

Everything in Vakriti 2.0 runs on one computer, with **no cloud accounts**:

- Logins use **dev auth** (a "Demo login" button, no password).
- The assistant runs **offline** (`VAKRITI_FAKE_LLM=true`) unless you set up Gemini.
- WhatsApp and push notifications are **simulated**.
- The government portal is the **fictional "Demo State e-Services"** in `Portal/`.

## 1. Prerequisites

| Tool | Version | Used by |
|---|---|---|
| [`uv`](https://docs.astral.sh/uv/) | any recent | Backend and Portal (it installs Python 3.12 for you) |
| Node.js + npm | 20 or newer | Web app (`Frontend/`) and mobile app (`Mobile/`) |
| `make`, `curl`, `lsof` | macOS / Linux built-ins | root `Makefile` and `dev.sh` |
| Android Studio + SDK | optional | Only to run the Android app on an emulator |
| `gcloud` | optional | Only for live Gemini (Vertex AI) or deployment |

If `uv` is not on your `PATH`, pass it in: `make UV=/path/to/uv setup` or `UV=/path/to/uv ./dev.sh`.

## 2. Accounts you need

| Account | Needed for | Needed locally? |
|---|---|---|
| None | Running and testing everything on your computer | — |
| Google Cloud project with billing | Live Gemini (Vertex AI), deployment | No |
| Google AI Studio key | Live Gemini without a Cloud project | No |
| Firebase (same project) | Real phone OTP and staff email login | No |
| Meta WhatsApp Business | Real WhatsApp messages | No |
| Expo (EAS) + Google Play Console | Building and publishing the Android app | No |

Apply for Meta WhatsApp verification and the Play Console account early: approval takes days to weeks.

## 3. Install

From the repository root:

```bash
make setup
```

This runs `uv sync` in `Backend/` and `Portal/`, `npm install` in `Frontend/` and `Mobile/`, and installs Chromium for the portal agent (`playwright install chromium`).

## 4. Env files (one per app)

`.env` files hold **settings only, never secrets**. Copy each example and change only what you need. Every value has a working local default, so you can also skip this step.

| App | Copy | Notes |
|---|---|---|
| Backend | `cp Backend/.env.example Backend/.env` | `VAKRITI_ENV=local` turns on dev auth, the env secrets backend and the in-process worker |
| Portal | `cp Portal/.env.example Portal/.env` | `PORTAL_ENV=local` turns on the dev OTP hooks and chaos modes |
| Web app | `cp Frontend/.env.example Frontend/.env` | Leave `VITE_FIREBASE_*` empty for the Demo login. `VITE_MOCK_API=true` runs the web app with no backend at all |
| Mobile | `cp Mobile/.env.example Mobile/.env` | `10.0.2.2` is your computer as seen from the Android emulator |

### Local secrets file

Secrets live in Secret Manager in the cloud. Locally they go in **`Backend/.env.secrets.local`**, which is gitignored:

```bash
cp Backend/.env.secrets.local.example Backend/.env.secrets.local
```

You can leave every value empty. Development fallbacks are used for the dev login key, the portal client and webhook secrets, and the task token. They apply only when `VAKRITI_ENV=local`. The portal uses the same dev values, so the two match without any setup. See [SECRETS.md](SECRETS.md) for the full list.

### Live Gemini (optional)

Choose one:

- **Vertex AI:** set `VAKRITI_GCP_PROJECT` in `Backend/.env`, then run `gcloud auth application-default login`.
- **AI Studio:** set `VAKRITI_USE_VERTEX=false` in `Backend/.env` and `GOOGLE_API_KEY=...` in `Backend/.env.secrets.local`.

`dev.sh` sees either one and turns the offline assistant off. To force a mode, set `VAKRITI_FAKE_LLM=true` or `false` yourself. In offline mode `dev.sh` also turns Gemini embeddings off (`VAKRITI_MEMORY_EMBEDDINGS=false`), so memory recall uses keyword matching and no credential warnings appear.

## 5. Run everything

```bash
make dev          # or ./dev.sh
```

| What | URL |
|---|---|
| Web app (CSC operator + district officer) | http://localhost:5173 |
| Backend API | http://localhost:8080 (health check: `/healthz`) |
| Demo portal (fictional Demo State e-Services) | http://localhost:8090 |

Press **Ctrl+C** once to stop all three. If one of them stops, `dev.sh` stops the others too.

`dev.sh` always runs the backend with `VAKRITI_ENV=local`, `VAKRITI_AUTH_MODE=dev` (Demo login) and `VAKRITI_SECRETS_BACKEND=env`.

To use other ports, set `PORTAL_PORT`, `API_PORT` and `WEB_PORT`, for example `PORTAL_PORT=38090 API_PORT=38080 WEB_PORT=35173 ./dev.sh`. `dev.sh` points the apps at each other for you, including the portal-link return address on both the portal and the backend.

`Backend/dev.sh` and `cd Backend && make dev` still work: they run the root `dev.sh`.

### Mobile app

The citizen app is an Expo **development build**, not Expo Go. With the backend running:

```bash
cd Mobile
npx expo run:android      # needs Android Studio, or build the dev client with EAS (see Mobile/README.md)
```

Checks that need no phone: `make mobile-verify` (types, lint, tests and an Android bundle export).

## 6. Demo accounts

**Web app and mobile app (dev auth, no password).** The login screen shows a **Demo login** while the Firebase settings are empty.

| Account | Role | Scope |
|---|---|---|
| `admin@demo.local` | platform_admin | Everything |
| `officer.north@demo.local` | district_officer | `D-NORTH` |
| `op1@demo.local` | csc_operator | `CSC-N-001` (North Market e-Sevai) |
| `+919000000001` | citizen | Own cases (mobile app) |

The step-up code for sensitive actions is **`123456`** in dev auth.

**Demo portal.** Log in with `9000000001` or `9000000002` and password **`demo1234`**. No SMS is sent: the OTP is shown on the page (`#dev-otp`) and at http://localhost:8090/dev/otp-latest.

## 7. Tests and checks

```bash
make test         # Backend (pytest), Portal (pytest), web (vitest), mobile (jest)
make lint         # ruff (Backend, Portal), eslint (web), expo lint + tsc (mobile)
make build-web    # production build of the web app into Frontend/dist
make check-scripts  # bash -n on every shell script (and shellcheck, if installed)
make migrate      # alembic upgrade head on VAKRITI_DATABASE_URL (local SQLite by default)
make e2e          # end-to-end suite in e2e/ (Backend virtualenv)
make web-smoke    # browser smoke test against a running `make dev`
make mobile-live  # mobile API contract test against a running backend
```

Each app also has its own commands, for example `cd Backend && make test`. Current test counts are in [EVALS.md](EVALS.md).

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| `uv was not found` | Install uv, or run `UV=/path/to/uv ./dev.sh` |
| `Port 8080 is already in use` | Stop the other program (`lsof -nP -iTCP:8080 -sTCP:LISTEN` shows it), or run with `API_PORT=...` |
| `Frontend/node_modules is missing` | Run `make setup` |
| Web app shows "network error" | Check that the API is up: `curl localhost:8080/healthz`. The dev server sends `/api` and `/ws` to port 8080 |
| Demo login is missing, a Firebase form shows instead | Empty the `VITE_FIREBASE_*` values in `Frontend/.env` |
| `dev login is disabled` (404) | The backend is not in local mode. Use `VAKRITI_ENV=local` (dev.sh sets it) |
| Assistant replies look canned | That is the offline assistant. Configure Gemini (section 4) |
| Portal link fails with a redirect error | The web app must run on port 5173, or be started by `dev.sh` with `WEB_PORT` (it then sets `PORTAL_EXTRA_REDIRECTS`, `VAKRITI_PORTAL_REDIRECT_URI` and `VITE_PORTAL_REDIRECT_URI` for that port) |
| Portal webhook signature fails | `VAKRITI_PORTAL_WEBHOOK_SECRET` and `PORTAL_WEBHOOK_SECRET` must match. Leave both empty locally |
| Old database errors after an update | Run `make migrate`, or delete `Backend/vakriti.db` and `Portal/portal.db` (local test data only) |
| Playwright cannot find Chromium | `cd Backend && uv run playwright install chromium` |
| Android emulator cannot reach the API | Use `10.0.2.2`, not `localhost`, in `Mobile/.env` |

## Main endpoints

The full API is in [CONTRACT.md](CONTRACT.md). The most used ones:

| Endpoint | Purpose |
|---|---|
| `POST /api/dev/login` | Dev token for a demo account (local only) |
| `GET /api/me` | The signed-in user |
| `POST /api/conversations`, `POST /api/conversations/{id}/messages` | Assistant chat (the reply streams as SSE) |
| `GET /api/cases`, `GET /api/cases/{id}` | Cases |
| `WS /ws/events/{case_id}`, `WS /ws/voice/{case_id}` | Live case events and live voice. Send the auth frame first |
| `POST /webhooks/portal` | Portal "submitted" / status webhook (HMAC) |
| `GET/POST /webhooks/whatsapp` | WhatsApp Cloud API webhook |
| `POST /tasks/track`, `/tasks/retention`, `/tasks/export`, `/tasks/jobs`, `/tasks/abuse-scan`, `/tasks/budget-alert` | Scheduled and queued work (OIDC in the cloud, `X-Dev-Task` header locally). The last two are wired by `deploy.sh` only when the backend serves them |
| `GET /healthz` | Health check |
