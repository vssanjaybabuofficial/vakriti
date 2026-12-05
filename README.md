<div align="center">

# Vakriti

### Speak it. File it. Track it.

**A Gemini Live voice agent that turns a code-mixed conversation at a CSC / e-Sevai counter<br/>into a submitted, tracked government welfare application.**

<p>
  <img alt="Gemini Live API" src="https://img.shields.io/badge/Gemini_Live_API-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white"/>
  <img alt="Vertex AI" src="https://img.shields.io/badge/Vertex_AI-4285F4?style=for-the-badge&logo=googlecloud&logoColor=white"/>
  <img alt="ADK" src="https://img.shields.io/badge/Agent_Development_Kit-34A853?style=for-the-badge&logo=google&logoColor=white"/>
  <img alt="Cloud Run" src="https://img.shields.io/badge/Cloud_Run-4285F4?style=for-the-badge&logo=googlecloud&logoColor=white"/>
</p>
<p>
  <img alt="Python" src="https://img.shields.io/badge/Python_3.12-3776AB?style=flat-square&logo=python&logoColor=white"/>
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white"/>
  <img alt="React" src="https://img.shields.io/badge/React_19-20232A?style=flat-square&logo=react&logoColor=61DAFB"/>
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white"/>
  <img alt="Vite" src="https://img.shields.io/badge/Vite-646CFF?style=flat-square&logo=vite&logoColor=white"/>
  <img alt="Playwright" src="https://img.shields.io/badge/Playwright-2EAD33?style=flat-square&logo=playwright&logoColor=white"/>
  <img alt="Tests" src="https://img.shields.io/badge/tests-49_passing-success?style=flat-square"/>
</p>

**Build with Google Gemini** · YourStory × Google Cloud × H2S · Team **Solarite** · Prototype<br/>
Problem statement: *Voice-Driven Agentic Workflow Automation*

[Setup](Docs/SETUP.md) · [Evals](Docs/EVALS.md) · [Deploy](Docs/DEPLOY.md) · [Frontend](Frontend/README.md) · [Backend](Backend/README.md)

</div>

---

## Brief about the idea

Vakriti lets a **Common Service Centre (CSC) operator file a citizen's welfare claim just by talking**, in Tamil, Hindi, English or code-mixed Tanglish / Hinglish. It checks eligibility, verifies documents, reads the form back for a spoken "yes", submits it, speaks the application reference number (ARN), and then keeps tracking the claim until it is paid.

<table>
  <tr>
    <td align="center" width="25%"><h2>~8 min</h2>per application,<br/>down from 30–45 min</td>
    <td align="center" width="25%"><h2>25 a day</h2>applications per operator,<br/>up from ~5</td>
    <td align="center" width="25%"><h2>~85%</h2>of workflow steps<br/>automated</td>
    <td align="center" width="25%"><h2>~60%</h2>gross margin:<br/>₹11 cost vs ₹30 price</td>
  </tr>
</table>
<sub>Targets from our unit model; to be validated in a pilot.</sub>

| | |
|---|---|
| **The user** | 5 lakh+ CSC / e-Sevai operators who file PM-JAY, CMCHIS, crop-insurance and pension claims for citizens |
| **The pain** | 30–45 min per applicant: manual eligibility checks, retyping into English forms, resizing documents, re-checking portals for weeks |
| **What Vakriti does** | Listens on a live Gemini Live call, checks eligibility, verifies documents, reads the form back for a spoken "yes", submits and speaks the ARN |
| **It keeps going** | Tracks every application, chases queries over WhatsApp and drafts grievances when an SLA is breached |
| **Humans stay in control** | OTP, affidavits, ambiguous cases and escalations always go to the operator |

> **Heard at the counter (Tanglish)**
> *"En appa-ku pona vaaram heart operation nadanthuchu. Ration card insurance-la claim panna mudiyuma?"*
> My father had heart surgery last week. Can we claim it under our ration-card insurance? → **Vakriti files the CMCHIS claim and replies with the ARN.**

---

## How Vakriti is different

| | Scheme chatbots / helplines | Manual CSC process today | **Vakriti** |
|---|---|---|---|
| **Outcome** | Tells you a scheme name | Operator types every form | **Files the application and speaks back the ARN** |
| **Language** | Mostly English or menu-driven | Operator translates in their head | **Native voice in Tamil, Hindi, Tanglish, Hinglish** |
| **Documents** | Not handled | Resized and renamed by hand | **Vision check, cross-document name match, auto-PDF < 200 KB** |
| **Errors** | Not caught | Found months later as rejections | **Caught before submission by read-back and rule checks** |
| **After filing** | Nothing | Rarely followed up | **Tracked every 5–7 days; queries and grievances handled** |
| **Safety** | Not applicable | Depends on the operator | **Deterministic rules decide; humans approve OTP, affidavit, escalation** |

<table>
  <tr>
    <td width="33%" valign="top">
      <h3>1. Voice to a completed transaction</h3>
      Not a chatbot that informs. One spoken conversation ends with a filed claim, an ARN and a WhatsApp receipt.<br/><br/>
      <sub><i>In the demo: Tanglish request to ARN in about 4 minutes</i></sub>
    </td>
    <td width="33%" valign="top">
      <h3>2. A domain layer Gemini alone lacks</h3>
      Versioned state rule engines, per-state portal adapters and document formats, tuned for CSC counters.<br/><br/>
      <sub><i>In the demo: CMCHIS rule cited, portal filled automatically</i></sub>
    </td>
    <td width="33%" valign="top">
      <h3>3. Safe by design</h3>
      Deterministic eligibility, spoken read-back, a 15-second undo, an append-only audit log and DPDP-ready consent.<br/><br/>
      <sub><i>In the demo: amount corrected by voice before submission</i></sub>
    </td>
  </tr>
</table>

---

## Features

<table>
  <tr>
    <td width="25%" valign="top"><h3>Real-time voice with barge-in</h3>Gemini Live native audio-to-audio, under 1 s to first audio. The agent stops talking the moment the user cuts in.<br/><br/><code>Gemini Live API</code></td>
    <td width="25%" valign="top"><h3>Speaks the way people speak</h3>Tamil, Hindi, English and code-mixed speech, with local names. <i>"Murugan… illa, Murugesan"</i> updates the case live.<br/><br/><code>Gemini Live API, multilingual</code></td>
    <td width="25%" valign="top"><h3>Eligibility rule engine</h3>Versioned state rules (PM-JAY, CMCHIS) decide pass or fail and cite rule IDs. Gemini explains the decision and lists the missing documents.<br/><br/><code>Gemini Pro + Vertex AI Search</code></td>
    <td width="25%" valign="top"><h3>Document vision and formatting</h3>Spots blur, cut-off seals and name mismatches, then turns phone photos into named PDFs under portal size limits.<br/><br/><code>Gemini Flash vision</code></td>
  </tr>
  <tr>
    <td width="25%" valign="top"><h3>Spoken read-back and undo</h3>Key fields are read back before any write: <i>"Sari-aa?"</i> to confirm, then a 15-second undo window and a hash-chained audit log.<br/><br/><code>Guardian agent + audit log</code></td>
    <td width="25%" valign="top"><h3>Portal execution</h3>A browser agent fills multi-step state portals, uploads files, pauses for the Aadhaar OTP and speaks the ARN.<br/><br/><code>Gemini vision + Playwright</code></td>
    <td width="25%" valign="top"><h3>Human-in-the-loop for exceptions</h3>Low confidence, duplicates, out-of-policy cases, affidavits and escalations go to the operator, with the field highlighted.<br/><br/><code>Case Supervisor + console</code></td>
    <td width="25%" valign="top"><h3>Tracking and grievance loop</h3>Checks status every 5–7 days, chases queries on WhatsApp or by voice call, and drafts CPGRAMS escalations on SLA breach.<br/><br/><code>Cloud Scheduler + Gemini Flash</code></td>
  </tr>
</table>

---

## Process flow: from a spoken request to a filed, tracked application

<p align="center"><img src="Docs/images/process-flow.svg" alt="Animated process flow: Speak → Understand → Check eligibility → Collect documents → Read back → Submit → Track, with the human checkpoint at each step" width="100%"/></p>

| 1 Speak | 2 Understand | 3 Check eligibility | 4 Collect documents | 5 Read back | 6 Submit | 7 Track |
|---|---|---|---|---|---|---|
| Tamil at the counter or on an IVR call | Gemini Live extracts and confirms names and numbers by voice | Rule engine picks the scheme, lists missing documents | Camera / WhatsApp photo, vision check, PDF < 200 KB | *"Sari-aa?"* + 15 s undo | Portal agent files it; ARN spoken + WhatsApp receipt | Status every 5–7 days until the money is paid |
| | Low confidence → operator types after 2 misses | Out-of-policy / duplicate → operator picks | Name mismatch → affidavit, operator approves | Spoken correction → only changed field re-read | Aadhaar OTP → citizen reads it aloud | Query / SLA breach → grievance draft approved |

---

## Architecture

<p align="center"><img src="Docs/images/architecture.svg" alt="Animated architecture: channels, Gemini Live voice gateway, ADK agent mesh behind the Guardian, tools and systems, and the agent memory and analytics plane" width="100%"/></p>

** Harness and ops plane.** Every agent is wrapped with shared case memory, tool schemas, retry budgets, per-step tracing and evals.

| Cloud Trace + Logging | Secret Manager, KMS, DLP | BigQuery eval + analytics store | Looker dashboard |
|---|---|---|---|
| every agent step traced | Aadhaar masking, DPDP consent | golden cases, regression evals, hourly audit + episode export | latency, automation %, HITL rate |

### How each agent works

Every agent runs Gemini inside a **harness loop**: *perceive → plan → act (JSON-schema function call) → observe → verify*. A failed verify retries up to 3 times (**L1**), escalates to the Case Supervisor to re-plan (**L2**), or asks a human (**L3**). Nothing reaches a system of record without passing through the **Guardian**.

<p align="center"><img src="Docs/images/agent-harness.svg" alt="Animated harness loop: perceive, plan, act, observe, verify, then commit, retry (L1), escalate (L2) or ask a human (L3)" width="100%"/></p>

| Agent | Gemini capability | Harness check | Human trigger |
|---|---|---|---|
| Voice Concierge | Gemini Live API, native audio | Entity read-back; ask again on low confidence | Two misses → operator types |
| Case Supervisor | Gemini Pro, ADK, A2A | Goal-state check, then re-plan (L2) | Ambiguous scheme choice |
| Intake | Gemini Flash, function calling | JSON-schema validation | — |
| Eligibility | Gemini Pro + Vertex AI Search | Must cite rule IDs; the rule engine decides | Out-of-policy override |
| Documents | Gemini Flash vision | Blur and seal check, cross-document name match | Approve affidavit |
| Portal Executor | Gemini vision + Playwright | Screenshot, DOM verify, self-healing selectors | Aadhaar OTP |
| Tracking | Gemini Flash, Cloud Scheduler | Status diff, SLA timer | Approve escalation |
| Guardian | Rule engine + Gemini critic | Policy check, read-back, 15 s undo | Final *"Sari-aa?"* |

> Gemini handles conversation and reasoning. **Deterministic rules and verified documents decide what gets submitted.**

### How agents remember

Every agent step writes to memory, and every model call reads from it. The **context pack** each agent receives holds the case state, lessons from earlier failures, the case history, relevant knowledge and procedures that worked before.

<p align="center"><img src="Docs/images/memory-flow.svg" alt="Animated memory flow: writes after every step go to Firestore, Memory Bank and Vector Search; recall embeds the query, searches Vector Search and Memory Bank, re-ranks and builds the context pack" width="100%"/></p>

| Memory | What it holds | Google Cloud | Locally (dev, tests) |
|---|---|---|---|
| **Semantic** | Scheme rules, package rates, empanelled hospitals, code-mixed glossary | Fact documents in **Firestore**, vectors in **Vertex AI Vector Search** (embedded with `gemini-embedding-001`) | SQLite + in-process similarity |
| **Lessons** | What went wrong before, from failed or degraded steps; near-duplicates merged | **Vertex AI Memory Bank** on the Agent Engine instance | SQLite (`lesson` namespace) |
| **Episodic** | One record per harness step: agent, action, outcome, why | **Firestore**, copied hourly to **BigQuery** | SQLite |
| **Procedural** | How-to that worked, such as healed portal selectors, with success and failure counts | **Firestore** (transactional updates) | SQLite |
| **Officer conversations** | ADK sessions and long-term officer memory | **Agent Engine sessions + Memory Bank** | ADK in-memory services |

Cases and the hash-chained audit log stay in **Cloud SQL**, because the hash chain needs transactions. If embeddings or Vector Search are unavailable, recall falls back to keyword matching and the agents keep working.

---

## Operator Console

<p align="center"><img src="Docs/images/operator-console.svg" alt="Animated Operator Console: the transcript fills in, agent actions light up in turn, a name is corrected, the affidavit is approved and the ARN arrives after the OTP" width="100%"/></p>

---

## Tech stack

<p align="center">
  <img src="https://skillicons.dev/icons?i=gcp,firebase,python,fastapi,react,ts,vite,nodejs,docker,sqlite,postgres&perline=11" alt="Tech icons"/>
</p>

| Area | Technologies |
|---|---|
| **Voice and AI** | Gemini Live API (native audio), Gemini Pro (planning, eligibility), Gemini Flash (extraction, vision / OCR) |
| **Agents** | Agent Development Kit (ADK), Vertex AI Agent Engine, A2A, Gemini Enterprise |
| **Backend** | Python 3.12, FastAPI, WebSockets, SQLAlchemy (SQLite locally, Cloud SQL in GCP), Firestore client, Playwright, `uv` |
| **Front end** | React 19, TypeScript, Vite, Web Audio (PCM worklet) |
| **Knowledge and data** | Vertex AI Search, Cloud SQL (cases, audit), Firestore (agent memory), Vertex AI Vector Search + embeddings (semantic recall), Agent Engine Memory Bank (lessons), Cloud Storage + CMEK, BigQuery |
| **Runtime** | Cloud Run, Cloud Run Jobs, Cloud Scheduler, Pub/Sub, Cloud Build |
| **Integrations** | WhatsApp Business (Meta Cloud API), Twilio / Exotel IVR media streams, CPGRAMS (grievance drafts) |
| **Security** | Secret Manager, Cloud KMS, Sensitive Data Protection, IAM, DPDP consent |

---

## What is real and what is mocked

| Real in the prototype | Mocked or simulated |
|---|---|
| Gemini Live native-audio voice with barge-in, transcripts and tool calling | State portal: `Backend/portal-mock/`, a realistic multi-step portal with chaos injection |
| Deterministic, versioned CMCHIS / PM-JAY rule engine that cites rule IDs | Aadhaar OTP: produced by the mock portal, but **typed by the operator for real** |
| Gemini Flash vision document checks, name cross-match, affidavit drafting, PDFs under 200 KB | 7-day tracking clock ("Skip ahead 7 days") |
| Guardian: policy check → spoken read-back → 15 s undo → hash-chained audit log | WhatsApp: real Meta Cloud API if configured, otherwise a simulated pane in the console |
| Playwright portal agent: retries, restarts, self-healing selectors, OTP hand-off to a human | |
| Human checkpoints: OTP, affidavit, field entry after 2 ASR misses, scheme choice, escalation | |
| Tracking agent, WhatsApp follow-ups, CPGRAMS grievance drafts | |
| ADK Case Supervisor plus specialist agents, deployable to Agent Engine / Gemini Enterprise | |
| IVR bridge (Twilio / Exotel media streams → the same Live session) | |
| Aadhaar / OTP masking before anything is logged or stored; DPDP consent timestamp | |

> **Note:** `portal-mock` is **not** a real government site. Real state portals are never automated in this prototype.

---

## Repository layout

```
BuildWithGemini
├── Frontend/         React operator console: live transcript, agent timeline, case card, HITL, undo, KPIs
├── Backend/          FastAPI voice gateway + Case Supervisor + agents
│   ├── app/            voice · agents · rules · guardian · harness · memory · docs · channels · security · store · telemetry
│   ├── tests/          49 tests, incl. the full offline case flow, portal chaos and the memory backends
│   ├── evals/          golden utterances, TTS synth, noise mixing, voice eval, portal chaos eval
│   ├── infra/          Dockerfiles, Cloud Build, GCP bootstrap + deploy, Agent Engine deploy
│   └── portal-mock/    mock TN CMCHIS portal with chaos modes
├── Docs/             setup, evals and deploy guides, animated diagrams
└── README.md
```

---

## Quick start

```bash
cd Backend  && uv sync && cp .env.example .env && uv run playwright install chromium
cd ../Frontend && npm install
cd ../Backend  && make dev        # portal-mock :8090 · API :8080 · console :5173
```

Open http://localhost:5173, press **Start conversation**, and speak.

| Guide | What's inside |
|---|---|
| [Docs/SETUP.md](Docs/SETUP.md) | Prerequisites, install, configuration variables, API endpoints |
| [Docs/EVALS.md](Docs/EVALS.md) | Tests, voice-in-noise and portal-chaos evals, reviewer evidence, targets |
| [Docs/DEPLOY.md](Docs/DEPLOY.md) | GCP bootstrap, Cloud Run deploy, Agent Engine, prototype limits |

---

## Roadmap

- Telugu, Kannada, Marathi and Bengali
- PM-JAY, PMFBY (crop insurance) and pension schemes end to end
- Live state-portal adapters after a pilot (1 district, 50 CSCs, 3 months)
- Gemini Enterprise workspace for district officers: plain-language case queries, escalation approvals

---

<div align="center">

**Team Solarite** · Team lead: Sanjay Babu V S

</div>
