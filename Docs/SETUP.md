# 🛠️ Setup and local development

[← Back to README](../README.md) · [Evals](EVALS.md) · [Deploy](DEPLOY.md)

## Prerequisites

- 🐍 Python 3.12 and [`uv`](https://docs.astral.sh/uv/)
- 🟩 Node.js 20+ and npm
- ☁️ A Google Cloud project with Vertex AI enabled **or** a Gemini API key from Google AI Studio
- 🧰 [`gcloud`](https://cloud.google.com/sdk/docs/install) CLI (for Vertex AI and deployment)

## Install and run

```bash
# Backend
cd Backend
uv sync
cp .env.example .env                    # set your project, or switch to an AI Studio key
gcloud auth application-default login   # only needed for Vertex AI
uv run playwright install chromium

# Frontend (operator console)
cd ../Frontend
npm install

# Start everything: mock portal :8090, API :8080, console :5173
cd ../Backend
./dev.sh                                # or: make dev
```

Open http://localhost:5173, press **Start conversation**, and speak. Upload document photos with **Counter** or **WhatsApp**.

For a single-server setup, run `npm run build` in `Frontend/`. The backend then serves `Frontend/dist` at http://localhost:8080.

## Configuration

All settings live in `Backend/.env` (see [`Backend/.env.example`](../Backend/.env.example)):

| Variable | Purpose | Default |
|---|---|---|
| `VAKRITI_USE_VERTEX` | Use Vertex AI (`true`) or an AI Studio key (`false`) | `true` |
| `VAKRITI_GCP_PROJECT` / `VAKRITI_GCP_LOCATION` | Vertex AI project and region | — / `us-central1` |
| `GOOGLE_API_KEY` | AI Studio key when `VAKRITI_USE_VERTEX=false` | — |
| `VAKRITI_LIVE_MODEL` | Gemini Live native-audio model | `gemini-live-2.5-flash-native-audio` |
| `VAKRITI_PRO_MODEL` / `VAKRITI_FLASH_MODEL` | Reasoning and vision models | `gemini-2.5-pro` / `gemini-2.5-flash` |
| `VAKRITI_DATABASE_URL` | Case database | `sqlite+aiosqlite:///./vakriti.db` |
| `VAKRITI_PORTAL_BASE_URL` | State portal (mock) | `http://localhost:8090` |
| `VAKRITI_DOC_VAULT_BUCKET` | GCS bucket for the document vault | local folder |
| `VAKRITI_WHATSAPP_TOKEN` / `VAKRITI_WHATSAPP_PHONE_ID` | Meta WhatsApp Cloud API | simulated pane |
| `VAKRITI_MEMORY_BACKEND` | Agent memory: `local` (case database) or `gcp` (Firestore + Vector Search + Memory Bank) | `local` |
| `VAKRITI_MEMORY_EMBEDDINGS` / `VAKRITI_EMBEDDING_MODEL` | Semantic recall with embeddings; off means keyword matching only | `true` / `gemini-embedding-001` |
| `VAKRITI_VECTOR_INDEX` / `VAKRITI_VECTOR_ENDPOINT` / `VAKRITI_VECTOR_LOCATION` | Vertex AI Vector Search resources (set by `deploy.sh`) | — / — / `asia-south1` |
| `VAKRITI_AGENT_ENGINE` | Agent Engine instance whose Memory Bank stores lessons (set by `deploy.sh`) | — |
| `VAKRITI_ANALYTICS_DATASET` | BigQuery dataset for the hourly audit + episode export | off |

Check current model IDs in the Vertex AI Model Garden before a demo.

## Main endpoints

| Endpoint | Purpose |
|---|---|
| `WS /ws/voice/{case_id}` | Browser audio ↔ Gemini Live session |
| `WS /ws/ivr` | Twilio / Exotel media stream into the same Live session |
| `WS /ws/events/{topic}` | Live agent timeline for the console |
| `POST /api/cases`, `GET /api/cases/{id}` | Create and inspect cases |
| `POST /api/cases/{id}/documents` | Upload document photos |
| `GET /api/hitl`, `POST /api/hitl/{req_id}` | Human checkpoints (OTP, affidavit, escalation) |
| `POST /api/proposals/{pid}/confirm \| undo \| commit` | Guardian read-back and undo window |
| `POST /api/tracking/skip` | Demo: skip the tracking clock ahead 7 days |
| `GET /api/metrics` | Live p50 / p95 latency per stage |
| `GET/POST /webhooks/whatsapp` | WhatsApp Cloud API webhook |
