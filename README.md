<div align="center">

# Vakriti 2.0

### Speak it. Draft it. Track it.

**An AI assistant that helps people apply for government welfare services, in Tamil, English or Hindi.**<br/>
It checks eligibility with fixed rules, prepares the documents, saves a **draft** on the portal after a human approves,<br/>
and then keeps tracking the application.

[Setup](Docs/SETUP.md) · [Deploy](Docs/DEPLOY.md) · [Tests and evals](Docs/EVALS.md) · [API contract](Docs/CONTRACT.md) · [Security](Docs/SECURITY.md) · [Secrets](Docs/SECRETS.md) · [Design](Docs/DESIGN.md)

</div>

---

## What it does

Applying for a welfare scheme is slow and confusing. People do not know if they are eligible, documents get rejected for small mistakes, and nobody follows up after filing.

Vakriti is an assistant that people can **talk or type to**. It:

1. **Understands** the request, in Tamil, English, Hindi or a mix.
2. **Checks eligibility** with fixed, versioned rules. The AI explains the result, but **the rules decide**, and every result cites a rule ID.
3. **Prepares documents:** checks photos for blur and name mismatches, and turns them into small PDFs the portal accepts.
4. **Asks a human to approve** a summary card. Nothing is written without a "yes", and there is a short undo window.
5. **Saves a draft** in the person's own portal account. **The agent never submits or pays.** The citizen or operator does that on the portal.
6. **Tracks** the application and sends updates by WhatsApp or push notification.

The portal in this repository is **"Demo State e-Services"**, a clearly **fictional** government-style portal with three services: a health insurance claim (DHAS), an elderly pension (DEP) and an income and community certificate (DIC). No real state, department or scheme is used anywhere.

## Three roles

| Role | App | What they can do |
|---|---|---|
| **Citizen** | Android app (`Mobile/`) | Sign in with a phone OTP. Chat by text or voice, upload documents, approve drafts, link their portal account, get updates |
| **CSC / e-Sevai operator** | Web app, `/csc` (`Frontend/`) | Everything a citizen can do, for many clients. Import a client's WhatsApp chat (with voice notes and PDFs) for chosen dates. Live voice at the counter |
| **District officer** (and platform admin) | Web app, `/officer` (`Frontend/`) | Dashboards and analytics, flagged users and fraud holds, block or unblock accounts, upload policy PDFs and publish rule changes, create operator accounts |

## Safety rules that never change

- **Fixed rules decide eligibility, not the AI.** The AI cannot change a rule result.
- **Every write goes through the Guardian** (a safety gate) and a tamper-proof, hash-chained audit log.
- **The agent only saves drafts.** A person submits and pays.
- **No portal passwords are ever stored.** Portal access uses OAuth with a limited, revocable token.
- **Fraud is detected and held, never judged by AI.** Suspicious cases go on hold until a human checks them.
- Aadhaar and phone numbers are masked before anything is logged.

## Architecture

```
   Citizen (Android, Expo)        CSC operator + District officer (web, React)
            │                                   │
            └──────────── HTTPS / WebSocket ────┘
                               │
                    ┌──────────▼──────────┐        ┌──────────────────────────┐
                    │  vakriti-api         │ OAuth  │  demo-portal              │
                    │  FastAPI             │◄──────►│  "Demo State e-Services"  │
                    │  assistant, rules,   │ webhook│  (fictional, own DB)      │
                    │  Guardian, audit     │        └──────────────────────────┘
                    └──┬───────┬───────┬──┘                    ▲
                       │       │       │ Cloud Tasks           │ drafts only
                       │       │  ┌────▼───────────────┐       │
                       │       │  │ vakriti-worker      │───────┘
                       │       │  │ portal agent        │
                       │       │  │ (Playwright), track │
                       │       │  └─────────────────────┘
          Gemini (Vertex AI)   Postgres (Cloud SQL)   Cloud Storage (KMS)
          text, vision, Live   cases, audit, memory   documents
                       │
          Firebase: Auth (phone OTP, email + MFA), App Check, push · WhatsApp Cloud API
```

| Folder | What it is | Stack |
|---|---|---|
| `Backend/` | API and worker: assistant, rules engine, Guardian, documents, portal agent, tracking, fraud checks | Python 3.12, FastAPI, SQLAlchemy + Alembic, Playwright, Google ADK, `uv` |
| `Portal/` | The fictional Demo State e-Services portal, with its own database | Python 3.12, FastAPI, Jinja |
| `Frontend/` | Web app for CSC operators and district officers | React 19, TypeScript, Vite |
| `Mobile/` | Citizen Android app | Expo (development build), React Native, TypeScript |
| `e2e/` | End-to-end tests across the apps | Python, Playwright |
| `Docs/` | Setup, deploy, tests, API contract, security, design | Markdown |
| `Backend/infra/` | Google Cloud scripts: `bootstrap.sh`, `deploy.sh`, `kill_switch.sh`, Dockerfiles, migrations | Bash, Cloud Build |

In the cloud: Cloud Run (API, worker, portal), Cloud SQL Postgres, Cloud Storage with KMS, Secret Manager, Cloud Tasks and Scheduler, Firebase Auth, App Check, FCM and Hosting, and Gemini on Vertex AI.

## Quick start (no cloud account needed)

You need [`uv`](https://docs.astral.sh/uv/) and Node.js 20+.

```bash
make setup     # install Python and npm packages, and Chromium for the portal agent
make dev       # portal :8090, API :8080, web app :5173. Ctrl+C stops all three
```

Open http://localhost:5173 and use **Demo login**:

| Account | Role |
|---|---|
| `op1@demo.local` | CSC operator (CSC-N-001) |
| `officer.north@demo.local` | District officer (D-NORTH) |
| `admin@demo.local` | Platform admin |
| `+919000000001` | Citizen (mobile app) |

The demo portal login is `9000000001`, password `demo1234`. Its OTP is shown on the page.

Locally, everything is **offline**: the assistant runs without Gemini (`VAKRITI_FAKE_LLM=true`), logins use dev auth, and WhatsApp and push are simulated. To use real Gemini, see [Docs/SETUP.md](Docs/SETUP.md).

Other useful commands:

```bash
make test           # all unit tests: Backend, Portal, web, mobile
make lint           # all linters and type checks
make e2e            # end-to-end suite
make mobile-verify  # mobile checks + Android bundle (no phone needed)
```

## Guides

| Guide | What is inside |
|---|---|
| [Docs/HANDOVER.md](Docs/HANDOVER.md) | What was built, test results, and the steps only you can finish |
| [Docs/SETUP.md](Docs/SETUP.md) | Install, env files, running locally, demo accounts, troubleshooting |
| [Docs/DEPLOY.md](Docs/DEPLOY.md) | Google Cloud bootstrap, Firebase setup, deploy, Play Store, WhatsApp, costs for the US$300 credit |
| [Docs/EVALS.md](Docs/EVALS.md) | Test commands and counts, live tests, evals |
| [Docs/CONTRACT.md](Docs/CONTRACT.md) | Roles, services, portal API, backend API |
| [Docs/SECURITY.md](Docs/SECURITY.md) | Threats, controls, incident steps |
| [Docs/SECRETS.md](Docs/SECRETS.md) | Every secret and where it lives |
| [Docs/DESIGN.md](Docs/DESIGN.md) | Design system for all apps |
| [Frontend/README.md](Frontend/README.md), [Mobile/README.md](Mobile/README.md), [Backend/README.md](Backend/README.md) | Per-app details |

## Status

Vakriti 2.0 is a **prototype**. The portal and the schemes are fictional, and the eligibility rules are illustrative. Real government portals are never automated. Before any pilot, the rules must be checked against real government orders, and a security review and penetration test must be done (see [Docs/SECURITY.md](Docs/SECURITY.md)).

---

<div align="center">

**Build with Google Gemini** · Team **Solarite** · Team lead: Sanjay Babu V S

</div>
