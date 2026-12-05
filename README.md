# Vakriti — Speak it. File it. Track it.

**A Gemini Live voice agent that turns a code-mixed conversation at a CSC / e-Sevai counter into a submitted, tracked government welfare application.**

Vakriti lets a Common Service Centre (CSC) operator file a citizen's welfare claim just by talking, in Tamil, Hindi, English or code-mixed Tanglish / Hinglish. It checks eligibility, verifies documents, reads the form back for a spoken "yes", submits it, speaks the application reference number (ARN), and then keeps tracking the claim until it is paid.

> Built for **Build with Google Gemini** (YourStory × Google Cloud × H2S) · Team **Solarite** · Prototype stage
> Problem statement: *Voice-Driven Agentic Workflow Automation*
> Idea submission deck: [`Docs/VakritiGoogleIdeaSubmission.pdf`](Docs/VakritiGoogleIdeaSubmission.pdf)

---

## Contents

- [The problem](#the-problem)
- [What Vakriti does](#what-vakriti-does)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [What is real and what is mocked](#what-is-real-and-what-is-mocked)
- [Repository layout](#repository-layout)
- [Getting started](#getting-started)
- [Tests and evals](#tests-and-evals)
- [Deploy to Google Cloud](#deploy-to-google-cloud)
- [Prototype limits](#prototype-limits)
- [Roadmap](#roadmap)

---

## The problem

India's 5 lakh+ CSC / e-Sevai operators file PM-JAY, CMCHIS, crop-insurance and pension claims on behalf of citizens. Each application takes **30–45 minutes**: manual eligibility checks, translating and retyping into English forms, resizing documents to portal limits, and re-checking portals for weeks. Errors surface months later as rejections, and filed cases are rarely followed up.

Heard at the counter (Tanglish):

> *"En appa-ku pona vaaram heart operation nadanthuchu. Ration card insurance-la claim panna mudiyuma?"*
> My father had heart surgery last week. Can we claim it under our ration-card insurance?

Vakriti hears that, files the CMCHIS claim, and replies with the ARN.

## What Vakriti does

| | Scheme chatbots / helplines | Manual CSC process | **Vakriti** |
|---|---|---|---|
| Outcome | Tells you a scheme name | Operator types every form | **Files the application and speaks back the ARN** |
| Language | Mostly English or menus | Operator translates in their head | **Native voice in Tamil, Hindi, Tanglish, Hinglish** |
| Documents | Not handled | Resized and renamed by hand | **Vision check, cross-document name match, auto-PDF < 200 KB** |
| Errors | Not caught | Found months later as rejections | **Caught before submission by read-back and rule checks** |
| After filing | Nothing | Rarely followed up | **Tracked every 5–7 days; queries and grievances handled** |
| Safety | n/a | Depends on the operator | **Deterministic rules decide; humans approve OTP, affidavit, escalation** |

**Key features**

- **Real-time voice with barge-in.** Gemini Live native audio-to-audio. The agent stops talking the moment the user cuts in.
- **Speaks the way people speak.** Code-mixed speech and local names: *"Murugan… illa, Murugesan"* corrects the case live.
- **Eligibility rule engine.** Versioned state rules (CMCHIS, PM-JAY) decide pass or fail and cite rule IDs. Gemini explains the decision and lists the missing documents.
- **Document vision and formatting.** Spots blur, cut-off seals and name mismatches, then turns phone photos into named PDFs under portal size limits.
- **Spoken read-back and undo.** Key fields are read back before any write (*"Sari-aa?"*), followed by a 15-second undo window and a hash-chained audit log.
- **Portal execution.** A browser agent fills the multi-step state portal, uploads files, pauses for the Aadhaar OTP and speaks the ARN.
- **Human-in-the-loop for exceptions.** Low confidence, duplicates, out-of-policy cases, affidavits and escalations go to the operator, with the field highlighted.
- **Tracking and grievance loop.** Checks status every 5–7 days, chases queries over WhatsApp, and drafts CPGRAMS escalations when an SLA is breached.

## How it works

```
1. Speak ─▶ 2. Understand ─▶ 3. Check eligibility ─▶ 4. Collect documents ─▶ 5. Read back ─▶ 6. Submit ─▶ 7. Track
   Tamil at    Gemini Live       Rule engine picks       Camera / WhatsApp       "Sari-aa?"       Portal agent    Status every
   the counter extracts and     scheme, lists           photo, vision check,    + 15 s undo      files; ARN      5–7 days until
   or on IVR   confirms fields  missing documents       PDF < 200 KB                             spoken back     money is paid
                  │                   │                      │                     │                │               │
                  ▼                   ▼                      ▼                     ▼                ▼               ▼
            Low confidence      Out-of-policy or       Name mismatch:        Spoken correction:  Aadhaar OTP:   Query or SLA
            → after 2 misses,   duplicate → explain,   affidavit drafted,    only the changed    citizen reads  breach → WhatsApp
            operator types      operator picks         operator approves     field re-read       it aloud       follow-up, grievance
```

The top row is automated by Gemini agents (about 8 minutes end to end). The bottom row is where the agent stops, asks again, or hands the step to the operator.

Every agent runs Gemini inside a **harness loop**: *perceive → plan → act (JSON-schema function call) → observe → verify*. A failed verify retries up to 3 times (L1), escalates to the Case Supervisor to re-plan (L2), or asks a human (L3). Nothing reaches a system of record without passing through the **Guardian** safety gate.

## Architecture

```mermaid
flowchart LR
    subgraph Channels
        OC[Operator Console<br/>React]
        IVR[IVR voice call<br/>Twilio / Exotel]
        WA[WhatsApp<br/>documents in, receipts out]
    end

    subgraph Voice["Real-time voice"]
        GL[Gemini Live API<br/>native audio, barge-in]
        GW[Voice gateway<br/>FastAPI on Cloud Run<br/>WebSocket + VAD]
    end

    subgraph Mesh["Agent mesh · ADK · Vertex AI Agent Engine"]
        VC[Voice Concierge]
        CS[Case Supervisor<br/>Gemini Pro, state machine]
        IN[Intake<br/>Gemini Flash]
        EL[Eligibility<br/>rules + RAG]
        DO[Documents<br/>Gemini vision]
        PO[Portal<br/>Playwright]
        TR[Tracking<br/>SLA timer]
        GU{{Guardian<br/>policy check · read-back · 15 s undo · audit log}}
    end

    subgraph Systems["Tools and systems"]
        RULES[(Scheme rules<br/>YAML + Vertex AI Search)]
        DB[(Case DB + audit log<br/>Cloud SQL)]
        VAULT[(Document vault<br/>Cloud Storage, CMEK)]
        PORTAL[State portal<br/>mocked]
        SCHED[Cloud Scheduler<br/>+ Pub/Sub]
    end

    OC <--> GW
    IVR <--> GW
    WA <--> GW
    GW <--> GL
    GL <--> VC
    VC <--> CS
    CS --> IN & EL & DO & PO & TR
    IN & EL & DO & PO & TR --> GU
    GU --> DB & VAULT & PORTAL
    EL --> RULES
    TR --> SCHED
    GU -. OTP, affidavit, escalation approvals .-> OC
```

**Ops plane.** Every agent step is traced to Cloud Trace and Cloud Logging. Secret Manager and Cloud KMS hold secrets and keys. Aadhaar numbers and OTPs are masked before anything is logged or stored, and a DPDP consent timestamp is recorded. Golden cases and regression evals run in BigQuery.

### Agents

| Agent | Gemini capability | Harness check | Human trigger |
|---|---|---|---|
| Voice Concierge | Gemini Live API, native audio | Entity read-back; ask again on low confidence | Two misses → operator types |
| Case Supervisor | Gemini Pro, ADK, A2A | Goal-state check, then re-plan (L2) | Ambiguous scheme choice |
| Intake | Gemini Flash, function calling | JSON-schema validation | — |
| Eligibility | Gemini Pro + Vertex AI Search | Must cite rule IDs; the rule engine decides | Out-of-policy override |
| Documents | Gemini Flash vision | Blur and seal check, cross-document name match | Approve affidavit |
| Portal Executor | Gemini vision + Playwright | Screenshot, DOM verify, self-healing selectors | Aadhaar OTP |
| Tracking | Gemini Flash, Cloud Scheduler | Status diff, SLA timer | Approve escalation |
| Guardian | Rule engine + Gemini critic | Policy check, read-back, 15 s undo | Final "Sari-aa?" |

Gemini handles conversation and reasoning. Deterministic rules and verified documents decide what gets submitted.

### Tech stack

| Area | Technologies |
|---|---|
| Voice and AI | Gemini Live API (native audio), Gemini Pro (planning, eligibility), Gemini Flash (extraction, vision / OCR) |
| Agents | Agent Development Kit (ADK), Vertex AI Agent Engine, A2A, Gemini Enterprise |
| Backend | Python 3.12, FastAPI, WebSockets, SQLAlchemy (SQLite locally, Cloud SQL in GCP), Playwright, `uv` |
| Front end | React 19, TypeScript, Vite, Web Audio (PCM worklet) |
| Data | Vertex AI Search, Cloud SQL, Cloud Storage + CMEK, BigQuery |
| Runtime | Cloud Run, Cloud Run Jobs, Cloud Scheduler, Pub/Sub, Cloud Build |
| Integrations | WhatsApp Business (Meta Cloud API), Twilio / Exotel IVR media streams, CPGRAMS (grievance drafts) |
| Security | Secret Manager, Cloud KMS, Sensitive Data Protection, IAM, DPDP consent |

## What is real and what is mocked

| Real in the prototype | Mocked or simulated |
|---|---|
| Gemini Live native-audio voice with barge-in, transcripts and tool calling | State portal: `portal-mock/`, a realistic multi-step portal with chaos injection |
| Deterministic, versioned CMCHIS / PM-JAY rule engine that cites rule IDs | Aadhaar OTP: produced by the mock portal, but **typed by the operator for real** |
| Gemini Flash vision document checks, name cross-match across documents, affidavit drafting, PDFs under 200 KB | 7-day tracking clock ("Skip ahead 7 days") |
| Guardian: policy check → spoken read-back → 15 s undo window → hash-chained audit log | WhatsApp: real Meta Cloud API if configured, otherwise a simulated pane in the console |
| Playwright portal agent: retries, restarts, self-healing selectors, OTP hand-off to a human | |
| Human checkpoints: OTP, affidavit, field entry after 2 ASR misses, scheme choice, escalation | |
| Tracking agent, WhatsApp follow-ups, CPGRAMS grievance drafts | |
| ADK Case Supervisor plus specialist agents, deployable to Agent Engine / Gemini Enterprise | |
| IVR bridge (Twilio / Exotel media streams → the same Live session) | |
| Aadhaar / OTP masking before anything is logged or stored; DPDP consent timestamp | |

> `portal-mock/` is **not** a real government site. Real state portals are never automated in this prototype.

## Repository layout

```
backend/              FastAPI voice gateway + Case Supervisor + agents (Cloud Run)
  app/voice/            Gemini Live bridge, prompts, tool declarations
  app/agents/           supervisor (state machine), intake, eligibility, documents, portal, tracking, adk_app (ADK mesh)
  app/rules/            versioned YAML scheme rules (cmchis_tn_v1, pmjay_v1) + deterministic engine
  app/guardian/         read-back, undo window, policy checks
  app/harness/          act → verify loop with L1 retry, L2 escalate, L3 human
  app/docs/             name matching, PDF builder, document vault
  app/channels/         WhatsApp, IVR
  app/security/         Aadhaar / OTP masking
  app/store/            case and audit-log models
  app/telemetry/        per-stage latency, Cloud Trace export
  tests/                32 tests, including the full offline case flow and portal chaos
console/              React operator console: live transcript, agent timeline, case card, HITL, undo, KPIs
portal-mock/          Mock TN CMCHIS portal with chaos modes
evals/                golden utterances, TTS synth, noise mixing, voice eval, portal chaos eval
infra/                Dockerfiles, Cloud Build, GCP bootstrap + deploy scripts, Agent Engine deploy
Docs/                 Idea submission deck
```

## Getting started

### Prerequisites

- Python 3.12 and [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ and npm
- A Google Cloud project with Vertex AI enabled **or** a Gemini API key from Google AI Studio
- [`gcloud`](https://cloud.google.com/sdk/docs/install) CLI (for Vertex AI and deployment)

### Install and run

```bash
# Backend
cd backend
uv sync
cp .env.example .env                    # set your project, or switch to an AI Studio key
gcloud auth application-default login   # only needed for Vertex AI
uv run playwright install chromium

# Console
cd ../console
npm install

# Start everything: mock portal :8090, API :8080, console :5173
cd ..
./dev.sh                                # or: make dev
```

Open http://localhost:5173, press **Start conversation**, and speak. Upload document photos with **Counter** or **WhatsApp**.

### Configuration

All settings live in `backend/.env` (see [`backend/.env.example`](backend/.env.example)):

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

Check current model IDs in the Vertex AI Model Garden before a demo.

### Main endpoints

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

## Tests and evals

```bash
make test           # backend: 32 tests, including the full offline case flow and portal chaos
make portal-eval    # 50 chaotic portal submissions (needs portal-mock on :8090)
make voice-eval     # synth golden utterances, mix crowd noise, run the voice eval (needs Vertex credentials)
```

### Reviewer feedback → evidence

| Feedback | How we prove it | Run |
|---|---|---|
| Reliable Tamil and Hinglish voice in crowded-centre noise | `evals/voice_eval.py`: 14 golden utterances × clean / 20 / 10 / 5 / 0 dB SNR crowd babble, streamed in real time through the production Live config. Reports entity accuracy, fallback rate and misses. Low start-of-speech sensitivity plus a browser noise-floor VAD stop crowd chatter from triggering barge-in. | `make voice-eval` |
| Resilient portal form-filling with a human OTP fallback | `evals/portal_chaos_eval.py`: 50 submissions with random slow pages, renamed fields, session expiry and HTTP 5xx. **Latest local run: 98% success, 2% handed to the operator, p50 5.8 s.** The OTP always comes from the operator, and a wrong OTP is asked for again. | `make portal-eval` |
| Validated end-to-end latency | Every stage is timed (`voice.first_audio`, `tool.*`, `portal.step*`, `portal.otp_human_wait`) and exported to Cloud Trace. The console shows p50/p95 live, and the voice eval reports first-audio p50/p95 against the < 1 s target. | `/api/metrics` |

For the strongest evidence, put real counter recordings in `evals/audio/human/<id>.wav` and real crowd ambience in `evals/noise/`.

### Targets

These come from our unit model and are to be validated in a pilot.

| Metric | Manual today | With Vakriti |
|---|---|---|
| Operator time per application | 30–45 min | ~8 min |
| Applications per operator per day | ~5 | ~25 |
| Workflow steps automated | 0% | ~85% |
| Document / format rejections | High, found late | Caught before submission |
| Cases followed up | Rarely | 100% tracked |
| First audio latency | — | < 1 s |

Estimated running cost is about **₹11 per completed workflow** against a ₹30 price, a gross margin of about 60%.

## Deploy to Google Cloud

```bash
brew install --cask google-cloud-sdk && gcloud auth login
PROJECT_ID=vakriti-proto BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX ./infra/bootstrap.sh
PROJECT_ID=vakriti-proto ./infra/deploy.sh
cd backend && uv run python ../infra/agent_engine_deploy.py --project vakriti-proto --bucket gs://vakriti-proto-doc-vault
```

`bootstrap.sh` enables the APIs and creates the service account, the CMEK document vault, Cloud SQL, the secrets, BigQuery, the Pub/Sub topic and the budget alerts. `deploy.sh` builds the images, deploys the mock portal and the voice gateway (which also serves the console) to Cloud Run, and wires the tracking scheduler.

## Prototype limits

These are deliberate choices for the prototype:

- **Single instance.** The backend runs as one Cloud Run instance (`max-instances=1`) because live sessions, human checkpoints and undo timers live in memory. To scale out, move the event bus and checkpoints to Pub/Sub and Memorystore.
- **Illustrative rules.** Scheme thresholds and package rates in `backend/app/rules/schemes/*.yaml` must be checked against the current Government Orders before any pilot.
- **No real portals.** Real state portals are never automated in the prototype. The `PortalAdapter` interface is where live adapters plug in after a pilot agreement.

## Roadmap

- Telugu, Kannada, Marathi and Bengali
- PM-JAY, PMFBY (crop insurance) and pension schemes end to end
- Live state-portal adapters after a pilot (1 district, 50 CSCs, 3 months)
- Gemini Enterprise workspace for district officers: plain-language case queries, escalation approvals

## Team

**Team Solarite** · Team lead: Sanjay Babu V S
