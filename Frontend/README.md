# 🖥️ Vakriti Operator Console

React 19 + TypeScript + Vite console that sits beside the live conversation at the CSC counter.

- 🎙️ **Live transcript**: citizen and Vakriti turns, with spoken corrections highlighted
- 🤖 **Agent action timeline**: every tool call, its result and its latency
- 🗂️ **Case card**: beneficiary, scheme, hospital, package, claim, documents, ARN
- 🧑‍💼 **Human checkpoints**: OTP entry, affidavit approval, escalation, the 15 s undo
- 📊 **KPIs**: cases today, % steps automated, checkpoints, p50/p95 latency

Mic audio is captured with a PCM AudioWorklet (`public/pcm-worklet.js`) and streamed over WebSocket.

## Run

```bash
npm install
npm run dev        # http://localhost:5173, proxies /api and /ws to the backend on :8000 (VITE_PROXY_TARGET)
npm run build      # outputs dist/, which the backend serves in production
```

Start the backend first: `cd ../Backend && uvicorn main:app --reload` (port 8000). `make dev` at the repo root
starts the portal, the backend on :8080 and this dev server together, and points the proxy at :8080 itself. See [Docs/SETUP.md](../Docs/SETUP.md).

## Configuration (`.env`, see `.env.example`)

| Variable | Default | What it does |
|---|---|---|
| `VITE_API_URL` / `VITE_WS_URL` | empty (same origin) | Backend base URL. Leave empty in dev to use the Vite proxy. |
| `VITE_PROXY_TARGET` | `http://localhost:8000` in `.env.example` | Dev server only: where `npm run dev` proxies `/api` and `/ws`. |
| `VITE_PORTAL_URL` | `http://localhost:8090` | Demo portal, for "Open in portal" links. |
| `VITE_PORTAL_REDIRECT_URI` | `http://localhost:5173/portal-linked` | OAuth return address for portal linking (route `/portal-linked`). |
| `VITE_MOCK_API` | `false` | `true` runs with built-in sample data and no backend. |
| `VITE_FIREBASE_*` | empty | Empty = "Demo login" with dev tokens. |

**Portal linking on another port.** The redirect URI must be accepted by both sides: the portal
(`PORTAL_EXTRA_REDIRECTS=<web>/portal-linked`) and the backend (`VAKRITI_PORTAL_REDIRECT_URI=<web>/portal-linked`;
the backend only accepts that value plus `http://localhost:5173/portal-linked` and `vakriti://portal-linked`).

## Smoke test against the live backend + portal

`e2e/smoke.py` drives real flows in headless Chromium (Playwright for Python, from the backend venv): demo login,
add client, consents, portal link (portal login + OTP + consent), a DHAS case chatted over SSE with the offline
assistant, document uploads, approval, undo window and the saved portal draft, then the WhatsApp import wizard
(generated export ZIP -> review -> apply to a new case). Then the district officer (overview, analytics, a
prompt-injection flag: audited conversation view -> hold cases, clear the hold, add an operator, block/unblock,
policy upload -> publish, audit log) and the platform admin (create an officer, kill switch on/off, roll the scheme
back). It fails on any console error. Against an older backend without `/api/officer/*` the officer and admin steps
are reported SKIPPED (`--strict` turns that into a failure).

```bash
# backend :26080 (offline), portal :26090, web :25173
cd Backend && VAKRITI_ENV=local VAKRITI_FAKE_LLM=true VAKRITI_SECRETS_BACKEND=env \
  VAKRITI_PORTAL_BASE_URL=http://localhost:26090 VAKRITI_ALLOWED_ORIGINS=http://localhost:25173 \
  VAKRITI_PORTAL_REDIRECT_URI=http://localhost:25173/portal-linked VAKRITI_RATE_LIMIT_PER_MIN=300 \
  uv run uvicorn app.main:app --port 26080
cd Portal && PORTAL_ENV=local PORTAL_BASE_URL=http://localhost:26090 \
  PORTAL_VAKRITI_WEBHOOK_URL=http://localhost:26080/webhooks/portal \
  PORTAL_EXTRA_REDIRECTS=http://localhost:25173/portal-linked uv run uvicorn portal.main:app --port 26090
cd Frontend && VITE_PROXY_TARGET=http://localhost:26080 VITE_PORTAL_URL=http://localhost:26090 \
  VITE_PORTAL_REDIRECT_URI=http://localhost:25173/portal-linked npx vite --port 25173 --strictPort
Backend/.venv/bin/python Frontend/e2e/smoke.py --shots /tmp/web_e2e   # from the repo root
```

The script runs the whole flow in about three minutes (about 360 web API calls, peaking near 210 in one minute), so
it needs a per-user rate limit far above the backend default of 30/min (`VAKRITI_RATE_LIMIT_PER_MIN=300`). Wait a
minute between runs. `--only csc|officer|admin` runs one part. Each run uses a
new phone number, ration card and document images, because the backend's claim checks put repeated beneficiaries
on hold.
