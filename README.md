# Vakriti — Speak it. File it. Track it.

A Gemini Live voice agent that turns a code-mixed (Tamil / Tanglish / Hindi / Hinglish) conversation at a
CSC / e-Sevai counter into a submitted, tracked welfare application (CMCHIS first, PM-JAY next).
Build with Google Gemini hackathon, prototype stage. Team Solarite.

## What is real and what is mocked

| Real in the prototype | Mocked or simulated |
|---|---|
| Gemini Live native-audio voice with barge-in, transcripts and tool calling | State portal: `portal-mock/`, a realistic multi-step portal with chaos injection |
| Deterministic, versioned CMCHIS / PM-JAY rule engine that cites rule IDs | Aadhaar OTP: produced by the mock portal; **typed by the operator for real** |
| Gemini Flash vision document checks, name cross-match across documents, affidavit drafting, PDFs under 200 KB | 7-day tracking clock ("Skip ahead 7 days") |
| Guardian: policy check → spoken read-back → 15 s undo window → hash-chained audit log | WhatsApp: real Meta Cloud API if configured, otherwise a simulated pane in the console |
| Playwright portal agent: retries, restarts, self-healing selectors, OTP hand-off to a human | |
| Human checkpoints: OTP, affidavit, field entry after 2 ASR misses, scheme choice, escalation | |
| Tracking agent, WhatsApp follow-ups, CPGRAMS grievance drafts | |
| ADK Case Supervisor plus specialist agents, deployable to Agent Engine / Gemini Enterprise | |
| IVR bridge (Twilio / Exotel media streams → the same Live session) | |
| Aadhaar / OTP masking before anything is logged or stored; DPDP consent timestamp | |

## Reviewer feedback → evidence

| Feedback | How we prove it | Run |
|---|---|---|
| Reliable Tamil and Hinglish voice in crowded-centre noise | `evals/voice_eval.py`: 14 golden utterances × clean / 20 / 10 / 5 / 0 dB SNR crowd babble, streamed in real time through the production Live config. Reports entity accuracy, fallback rate and misses. Low start-of-speech sensitivity plus a browser noise-floor VAD stop crowd chatter from triggering barge-in. | `make voice-eval` |
| Resilient portal form-filling with a human OTP fallback | `evals/portal_chaos_eval.py`: 50 submissions with random slow pages, renamed fields, session expiry and HTTP 5xx. **Latest local run: 98% success, 2% handed to the operator, p50 5.8 s.** The OTP always comes from the operator, and a wrong OTP gets re-asked. | `make portal-eval` |
| Validated end-to-end latency | Every stage is timed (`voice.first_audio`, `tool.*`, `portal.step*`, `portal.otp_human_wait`) and exported to Cloud Trace. The console shows p50/p95 live, and the voice eval reports first-audio p50/p95 against the < 1 s target. | `/api/metrics` |

## Layout

```
backend/        FastAPI voice gateway + Case Supervisor + agents (Cloud Run)
  app/voice/       Gemini Live bridge, prompts, tool declarations
  app/agents/      supervisor (state machine), intake, eligibility, documents, portal, tracking, adk_app (ADK mesh)
  app/rules/       versioned YAML scheme rules + deterministic engine
  app/guardian/    read-back, undo window, policy checks
  app/harness/     act → verify loop with L1 retry, L2 escalate, L3 human
  app/channels/    WhatsApp, IVR
console/        React operator console (live transcript, agent timeline, case card, HITL, undo, KPIs)
portal-mock/    Mock TN CMCHIS portal with chaos modes (NOT a real government site)
evals/          golden utterances, TTS synth, noise mixing, voice eval, portal chaos eval
infra/          Dockerfiles, Cloud Build, GCP bootstrap + deploy scripts, Agent Engine deploy
```

## Run locally

```bash
cd backend && uv sync && cp .env.example .env     # set project, or use an AI Studio key
gcloud auth application-default login             # for Vertex
uv run playwright install chromium
cd ../console && npm install
cd .. && ./dev.sh                                 # portal :8090, API :8080, console :5173
```

Open http://localhost:5173, press **Start conversation**, and speak. Upload document photos with **Counter** or **WhatsApp**.

## Tests and evals

```bash
cd backend
uv run pytest -q                                  # 32 tests, including the full offline case flow and portal chaos
uv run python ../evals/portal_chaos_eval.py --runs 50          # needs portal-mock on :8090
uv run python ../evals/synth.py && uv run python ../evals/noise_mix.py
uv run python ../evals/voice_eval.py              # needs Vertex credentials
```

Put real counter recordings in `evals/audio/human/<id>.wav` and real crowd ambience in `evals/noise/`
for the strongest evidence.

## Deploy to Google Cloud

```bash
brew install --cask google-cloud-sdk && gcloud auth login
PROJECT_ID=vakriti-proto BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX ./infra/bootstrap.sh
PROJECT_ID=vakriti-proto ./infra/deploy.sh
cd backend && uv run python ../infra/agent_engine_deploy.py --project vakriti-proto --bucket gs://vakriti-proto-doc-vault
```

The bootstrap script enables the APIs and creates the service account, the CMEK document vault, Cloud SQL, the secrets, BigQuery, the Pub/Sub topic and the budget alerts.

### Prototype limits (deliberate)

- **Single instance.** The backend runs as one Cloud Run instance (`max-instances=1`) because live sessions, human checkpoints and undo timers live in memory. To scale out, move the event bus and checkpoints to Pub/Sub and Memorystore.
- **Illustrative rules.** Scheme thresholds and package rates in `app/rules/schemes/*.yaml` must be checked against the current Government Orders before any pilot.
- **No real portals.** Real state portals are never automated in the prototype. The `PortalAdapter` interface is the drop-in point for live adapters after a pilot agreement.
