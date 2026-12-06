# ⚙️ Vakriti Backend

FastAPI voice gateway, Case Supervisor and specialist agents (Cloud Run), plus the evals, infra and mock portal that support them.

```
Backend/
├── app/
│   ├── voice/        🎙️ Gemini Live bridge, prompts, tool declarations
│   ├── agents/       🤖 supervisor (state machine), intake, eligibility, documents, portal, tracking, adk_app (ADK mesh)
│   ├── rules/        ⚖️ versioned YAML scheme rules (cmchis_tn_v1, pmjay_v1) + deterministic engine
│   ├── guardian/     🛡️ read-back, undo window, policy checks
│   ├── harness/      🔁 act → verify loop with L1 retry, L2 escalate, L3 human; context packs
│   ├── memory/       🧠 semantic, lesson, episodic, procedural memory: local (SQL) or GCP (Firestore, Vector Search, Memory Bank)
│   ├── docs/         📄 name matching, PDF builder, document vault
│   ├── channels/     💬 WhatsApp, IVR
│   ├── security/     🔒 Aadhaar / OTP masking, Secret Manager
│   ├── store/        🗄️ case and audit-log models, BigQuery export
│   └── telemetry/    📈 per-stage latency, Cloud Trace export
├── tests/            ✅ 49 tests, including the full offline case flow, portal chaos and the memory backends
├── evals/            🧪 golden utterances, TTS synth, noise mixing, voice eval, portal chaos eval
├── infra/            ☁️ Dockerfiles, Cloud Build, GCP bootstrap + deploy scripts, Agent Engine deploy
├── portal-mock/      🏛️ mock TN CMCHIS portal with chaos modes (not a real government site)
├── Makefile
└── dev.sh            runs portal-mock :8090, API :8080 and the Frontend dev server :5173
```

## Run on its own

```bash
cd Backend
uv sync && cp .env.example .env        # first time only
source .venv/bin/activate
uvicorn main:app --reload              # http://localhost:8000 (or: uv run uvicorn main:app --reload)
```

`main.py` re-exports `app.main:app`. Run the web app with `cd Frontend && npm run dev`; it proxies to :8000.
Portal linking also needs the demo portal: `cd Portal && uv run uvicorn portal.main:app --port 8090`.

## Commands

```bash
uv sync && cp .env.example .env
make dev            # everything, locally
make test           # pytest
make portal-eval    # portal chaos eval (needs portal-mock on :8090)
make voice-eval     # voice-in-noise eval (needs Vertex credentials)
```

See [Docs/SETUP.md](../Docs/SETUP.md), [Docs/EVALS.md](../Docs/EVALS.md) and [Docs/DEPLOY.md](../Docs/DEPLOY.md).
