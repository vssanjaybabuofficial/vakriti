# Deploy Vakriti 2.0 to Google Cloud

[← Back to README](../README.md) · [Setup](SETUP.md) · [Evals](EVALS.md) · [Secrets](SECRETS.md) · [Security](SECURITY.md)

This guide takes you from an empty Google Cloud project to a running Vakriti: the API, the worker, the demo portal, the web app and the Android app. It is written for the **US$300 free credit**, so everything scales to zero when nobody is using it.

Run every command from the **repository root**.

| Step | What | Who does it |
|---|---|---|
| 1 | `bootstrap.sh`: cloud resources | Script |
| 2 | Firebase console: logins, App Check, app configs | You, by hand |
| 3 | Fill in secrets | You |
| 4 | `deploy.sh`: build and deploy everything | Script |
| 5 | First platform admin | One command |
| 6 | Agent Engine and Gemini Enterprise (optional) | Script + console |
| 7 | Android app: EAS build and Play Console | You |
| 8 | Meta WhatsApp templates | You |
| 9 | Cost controls | Already on; check them |

> Apply for **Meta WhatsApp Business verification** and a **Google Play Console** account on day one. Approval takes days to weeks. Everything else works while you wait (WhatsApp stays simulated).

## What runs where

| Piece | Google Cloud service | Scales to zero? |
|---|---|---|
| `vakriti-api` (FastAPI: chat, voice WebSocket, webhooks) | Cloud Run, public | Yes (min 0; `DEMO_MODE=1` keeps 1 warm) |
| `vakriti-worker` (same image: portal drafts with Chromium, tracking, retention) | Cloud Run, **internal only**, called by Cloud Tasks and Scheduler with OIDC | Yes |
| `demo-portal` (fictional Demo State e-Services) | Cloud Run, public | Yes |
| `vakriti-migrate` (pgvector + `alembic upgrade head`) | Cloud Run Job, run by every deploy | Runs and stops |
| Web app (CSC operator + district officer) | Firebase Hosting | Static files |
| Database (`vakriti` + `portal` databases) | Cloud SQL Postgres 16, smallest shared-core tier | No (always on, smallest tier) |
| Documents, policies, WhatsApp imports, portal uploads | Cloud Storage (document vault encrypted with a KMS key) | Pay per GB |
| Secrets | Secret Manager | Pay per secret version |
| Logins | Firebase Auth (Identity Platform): phone OTP for citizens, email + password + MFA for staff | Pay per SMS |
| Push | Firebase Cloud Messaging | Free |
| AI | Gemini on Vertex AI (text, vision, Live voice) | Pay per use |

## Before you start

```bash
brew install --cask google-cloud-sdk
gcloud auth login
gcloud auth application-default login     # only if you will run agent_engine_deploy.py from this computer
npm install -g firebase-tools && firebase login   # deploy.sh can also use npx firebase-tools
```

You need a Google Cloud **billing account** with the credit (`gcloud billing accounts list`).

## Step 1. Bootstrap the project (once)

```bash
PROJECT_ID=my-vakriti BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX ./Backend/infra/bootstrap.sh
# or: make bootstrap PROJECT_ID=my-vakriti
```

It is **safe to run again**: every step checks first and only creates what is missing. Region is `asia-south1` (Mumbai) unless you set `REGION`.

What it creates:

| Resource | Details |
|---|---|
| APIs | Run, Cloud Build, Artifact Registry, Cloud SQL, Storage, Secret Manager, KMS, Cloud Tasks, Scheduler, Pub/Sub, Logging, Monitoring, Trace, Vertex AI, Model Armor, Identity Toolkit, Firebase, Hosting, FCM, App Check, Play Integrity, reCAPTCHA Enterprise, Billing Budgets |
| Service accounts (one per service) | `vakriti-api`, `vakriti-worker`, `demo-portal`, `vakriti-tasks` (the OIDC identity for Cloud Tasks, Scheduler and the budget push), `vakriti-build`. Bucket, key and secret access is granted per resource, not project-wide |
| KMS keyring `vakriti` | `doc-vault` (bucket encryption), `portal-tokens` (encrypts portal refresh tokens), `portal-jwt` (RSA signing key for the portal's tokens). Symmetric keys rotate every 90 days |
| Buckets | `<project>-doc-vault` (KMS-encrypted), `<project>-policy-docs`, `<project>-wa-imports` (files deleted after 7 days), `<project>-portal-uploads`. All private |
| Cloud SQL | `vakriti-db`, Postgres 16, `db-f1-micro`, 10 GB. Databases `vakriti` and `portal`, each with its own user. pgvector is switched on by the migration job |
| Secret Manager | Every id in `Backend/app/security/secrets.py`, plus the portal's. Database URLs and shared random secrets are generated; the rest are empty placeholders for you to fill |
| Cloud Tasks | Queue `vakriti-jobs` (3 attempts, 4 at a time) |
| Artifact Registry | Repository `vakriti`, keeps the 5 newest images |
| Budget | `vakriti-budget`, US$300, alerts at US$50 / 150 / 250 and 100%, published to Pub/Sub topic `vakriti-budget-alerts` |

Options:

| Variable | Default | Meaning |
|---|---|---|
| `BUDGET_USD`, `BUDGET_ALERTS_USD` | `300`, `"50 150 250"` | Budget and alert amounts |
| `BUDGET_CURRENCY` | `USD` | Must match the billing account. For an INR account use `INR` and INR amounts |
| `DB_TIER` | `db-f1-micro` | Cloud SQL machine size |
| `ENABLE_BIGQUERY=1` | off | BigQuery dataset `vakriti` for analytics export |
| `ENABLE_VECTOR_SEARCH=1` | off | Firestore memory + an always-on Vertex AI Vector Search endpoint. **Costs about US$70 a month even with no traffic.** Memory stays on Postgres without it |

## Step 2. Firebase console (by hand)

Open `https://console.firebase.google.com/project/<PROJECT_ID>`. Bootstrap already added Firebase to the project.

1. **Authentication > Sign-in method**
   - Turn on **Phone** (citizens) and **Email/Password** (staff).
   - Upgrade to **Firebase Authentication with Identity Platform** if asked. Multi-factor needs it.
   - Under **Advanced > Multi-factor authentication**, turn on **SMS**. Staff must enrol a second factor.
   - Add **test phone numbers** (for example `+91 90000 00001` with code `123456`) so you can test without paying for SMS.
2. **Authentication > Settings > SMS region policy:** choose **Allow** and pick **India (IN)** only. This blocks SMS-fraud traffic to other countries.
3. **Authentication > Settings > Authorized domains:** check that `<PROJECT_ID>.web.app` and `<PROJECT_ID>.firebaseapp.com` are listed. Add your custom domain if you use one.
4. **Project settings > Your apps > Add app > Android**
   - Package name `in.demo.vakriti`.
   - Add the **SHA-256** fingerprint of your app signing key (from EAS: `eas credentials`, and later the Play Console **App signing** page).
   - Download **`google-services.json`**. **Never commit it.** Upload it to EAS as a file variable (step 7).
5. **Project settings > Your apps > Add app > Web**
   - Copy the config into `Frontend/.env.production` (not committed):

     ```
     VITE_FIREBASE_API_KEY=...
     VITE_FIREBASE_AUTH_DOMAIN=<PROJECT_ID>.firebaseapp.com
     VITE_FIREBASE_PROJECT_ID=<PROJECT_ID>
     VITE_FIREBASE_APP_ID=...
     VITE_FIREBASE_MESSAGING_SENDER_ID=...
     VITE_RECAPTCHA_ENTERPRISE_SITE_KEY=...
     ```

     These are public identifiers, not secrets. Without them the deployed web app has no way to sign in (dev login is off in the cloud).
6. **App Check**
   - Android app: provider **Play Integrity**.
   - Web app: provider **reCAPTCHA Enterprise**. Create the site key in the reCAPTCHA console for your web domains and put it in `VITE_RECAPTCHA_ENTERPRISE_SITE_KEY`.
   - Leave enforcement **off** at first. When the apps send valid tokens (App Check > Metrics), redeploy with `APPCHECK_ENFORCE=true`.

## Step 3. Fill in the secrets

Bootstrap generated the database URLs and the shared random secrets (`portal-client-secret`, `portal-webhook-secret`, `portal-session-secret`, `token-encryption-key`, `whatsapp-verify-token`, `ivr-stream-key`). Fill in only what you use:

```bash
printf '%s' "$VALUE" | gcloud secrets versions add whatsapp-token --data-file=-
```

| Secret | Fill it when |
|---|---|
| `whatsapp-token`, `whatsapp-phone-id`, `whatsapp-app-secret` | You have Meta WhatsApp Business (step 8). Empty = simulated WhatsApp |
| `gemini-api-key` | Only for AI Studio instead of Vertex AI. Leave empty in the cloud |
| `twilio-auth-token` | Only for the phone (IVR) channel |

`dev-jwt-secret` and `tasks-dev-token` are **local only** and are not created in the cloud. The full list, with what each secret does, is in [SECRETS.md](SECRETS.md).

## Step 4. Deploy

```bash
PROJECT_ID=my-vakriti ./Backend/infra/deploy.sh
# or: make deploy PROJECT_ID=my-vakriti
```

In order, it:

1. Builds the `backend` and `portal` images with Cloud Build. Only the files the images need are uploaded: no `.env`, no local databases, no keys.
2. Runs the **`vakriti-migrate`** Cloud Run Job: pgvector, then `alembic upgrade head`. The deploy stops if this fails.
3. Deploys `vakriti-worker` (internal only), `vakriti-api` (public) and `demo-portal` (public). Settings go in as env vars; the backend reads its secrets from Secret Manager by id, and the portal gets its four secrets mounted from Secret Manager.
   - Backend: `VAKRITI_ENV=prod`, `VAKRITI_AUTH_MODE=firebase`, `VAKRITI_SECRETS_BACKEND=gcp`, `VAKRITI_PORTAL_MODE=draft`, `VAKRITI_WORKER_MODE=cloud_tasks`.
   - Portal: `PORTAL_ENV=prod`, JWTs signed by the `portal-jwt` KMS key, uploads in Cloud Storage.
4. Creates Cloud Scheduler jobs with OIDC tokens from `vakriti-tasks`:

   | Job | When (IST) | Calls |
   |---|---|---|
   | `vakriti-track` | 09:00 daily | `/tasks/track` (portal status sync) |
   | `vakriti-retention` | 02:30 daily | `/tasks/retention` (deletes data past its retention time) |
   | `vakriti-abuse-scan` | every hour | `/tasks/abuse-scan` |
   | `vakriti-export` | every hour, only with `ANALYTICS_DATASET` | `/tasks/export` |

   It also creates the Pub/Sub push subscription `vakriti-budget-push`, which sends budget alerts to `/tasks/budget-alert` on `vakriti-api`. When the actual spend reaches the whole budget (`VAKRITI_BUDGET_KILL_THRESHOLD`, default 1.0), the API pauses live voice. This switch lives in the running instance: it resets when the instance restarts and comes back on with the next budget notification (Cloud Billing sends them several times a day). The backend documents `POST /api/admin/kill-switch` (platform admin) to lift it; a restart of the API also clears it. The abuse scan and the budget push are wired only when the backend code being deployed serves those endpoints (`ENABLE_ABUSE_SCAN` / `ENABLE_BUDGET_PUSH` = `auto`); the deploy prints a warning when it skips one.
5. Builds the web app and deploys it to Firebase Hosting (`https://<PROJECT_ID>.web.app`).
6. Adds uptime checks on `/healthz` for the API and the portal, and a log exclusion that drops any log line carrying a request body, form data or an `Authorization` header.

Useful options:

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_MODE=1` | off | Keep one API instance warm for a live demo (no cold start). About US$1.5 a day. **Redeploy without it afterwards** |
| `APPCHECK_ENFORCE` | `false` | `true` once App Check works (step 2.6) |
| `KILL_SWITCH` | `false` | `true` deploys with live voice paused |
| `AI_REGION` | `us-central1` | Gemini Live region. If there is no Indian region for Live, this is a cross-border transfer: disclose it in the privacy notice (DPDP) |
| `MODEL_ARMOR_TEMPLATE` | empty | `projects/<p>/locations/<l>/templates/<id>` to screen prompts and replies |
| `WEB_API_MODE` | `direct` | `direct`: the web app calls the API URL (CORS allows the web origins). `rewrite`: same-origin `/api` through Hosting, but Hosting cuts requests at 60 s and may buffer streamed chat replies |
| `WEB_URL`, `EXTRA_ORIGINS` | `https://<PROJECT_ID>.web.app`, empty | For a custom domain: set both |
| `IMAGE_TAG` | new tag | Re-deploy already built images without building again |
| `SKIP_WEB=1` | off | Skip the web app |

At the end it prints the URLs. Set the WhatsApp webhook in Meta to `<API URL>/webhooks/whatsapp` (step 8).

## Step 5. First platform admin (once)

Staff accounts must exist before they can sign in, and only an admin can create officers. Create the first admin with the migrate job's image and permissions:

```bash
gcloud run jobs execute vakriti-migrate --region=asia-south1 --wait \
  --args=infra/create_admin.py,--email=you@example.org
```

This adds the `platform_admin` row and a Firebase user with the `role` claim. Then, in the Firebase console, **Authentication > Users > ⋮ > Reset password** sends the person a link to set a password. They enrol SMS multi-factor on first sign-in. Everyone else is created from the web app: the admin creates district officers, and officers create CSC operators.

## Step 6. Agent Engine and Gemini Enterprise (optional)

The officer's Case Supervisor agent can run on Vertex AI Agent Engine and be added to Gemini Enterprise:

```bash
cd Backend && uv run python infra/agent_engine_deploy.py --project my-vakriti --bucket gs://my-vakriti-doc-vault
```

- It runs as `vakriti-api` and keeps memory `local` (the case database). `--memory-backend gcp` needs `ENABLE_VECTOR_SEARCH=1`, which costs about US$70 a month.
- Agent Engine needs to reach Cloud SQL (public IP with the connector, or Private Service Connect).
- Re-run `deploy.sh` with `AGENT_ENGINE=<the printed resource name>` so the API stores lessons in its Memory Bank.
- Then in **Gemini Enterprise > Agents > Add agent > Agent Engine**, paste the same resource name.
- Agent Engine bills while it runs. Delete it after the demo if you do not need it.

## Step 7. Android app: EAS and Play Console

Details are in [Mobile/README.md](../Mobile/README.md).

1. Create an Expo account and project: `cd Mobile && npx eas-cli login && npx eas-cli init`. Put the project id in `EXPO_PUBLIC_EAS_PROJECT_ID`.
2. Upload `google-services.json` as a **file** environment variable named `GOOGLE_SERVICES_JSON` (EAS dashboard, or `eas env:create --type file`).
3. Set the production values for the `production` profile: `EXPO_PUBLIC_API_URL=<API URL>`, `EXPO_PUBLIC_WS_URL=wss://<API host>`, `EXPO_PUBLIC_PORTAL_URL=<portal URL>`, `EXPO_PUBLIC_FIREBASE_PROJECT_ID=<PROJECT_ID>`.
4. Build: `npx eas-cli build --platform android --profile production` (an `.aab`).
5. Play Console: create the app `in.demo.vakriti`, fill in the data safety form (microphone, camera, phone number, documents) and the privacy policy URL, and upload to **Internal testing** (`npx eas-cli submit --platform android`).
6. Add the Play **App signing** SHA-256 to Firebase (step 2.4) so Phone Auth and Play Integrity work in Play builds.
7. A new personal Play account must run a **closed test with 12 testers for 14 days** before production access.

## Step 8. Meta WhatsApp templates

1. In Meta Business Suite, verify the business and add a WhatsApp Business phone number.
2. Create these **Utility** templates in English, Tamil and Hindi:

   | Template | Purpose | Example body |
   |---|---|---|
   | `application_status_update` | Status changes | "Your application {{1}} is now: {{2}}." |
   | `application_query_raised` | The department asked a question | "The office asked a question about application {{1}}. Please open Vakriti to reply." |

3. Webhook: callback URL `<API URL>/webhooks/whatsapp`, verify token = the value of the `whatsapp-verify-token` secret (`gcloud secrets versions access latest --secret=whatsapp-verify-token`). Subscribe to `messages`.
4. Fill `whatsapp-token` (a permanent system-user token), `whatsapp-phone-id` and `whatsapp-app-secret` (step 3). Set `WHATSAPP_WABA_ID` when you run `deploy.sh`. No redeploy is needed for secrets alone, but new instances pick them up only after a restart (deploy again, or wait for scale to zero).

Free-form replies work only inside the 24-hour customer-service window. Outside it the backend sends the templates above.

## Step 9. Cost controls

What keeps the bill small, all on by default:

- Every Cloud Run service has **min instances 0** (unless `DEMO_MODE=1`), and the API has **max 1 instance**.
- **No always-on Vector Search** (`ENABLE_VECTOR_SEARCH` is off). Agent memory lives in Postgres.
- Cloud SQL is the **smallest tier**.
- Per-user **quotas** (messages and Live voice seconds per day) and **Flash / Flash-Lite** models by default.
- **SMS region policy** limits phone OTP to India.
- WhatsApp imports are deleted after 7 days. Old container images are cleaned up.
- **Budget alerts** at US$50, 150 and 250 by e-mail, and to Pub/Sub. When actual spend reaches the full budget, the API pauses live voice by itself. For a firm stop at a lower amount, use `kill_switch.sh` below.

**Kill switch.** Pause live voice without a redeploy (chat, drafts and tracking keep working):

```bash
PROJECT_ID=my-vakriti ./Backend/infra/kill_switch.sh on       # pause live voice
PROJECT_ID=my-vakriti ./Backend/infra/kill_switch.sh off      # resume
PROJECT_ID=my-vakriti ./Backend/infra/kill_switch.sh stop     # also scale everything to max 1 and pause scheduler jobs
PROJECT_ID=my-vakriti ./Backend/infra/kill_switch.sh status
```

A redeploy sets the switch back to `KILL_SWITCH` (default off).

### Monthly cost estimate (US$300 credit)

These are **rough planning numbers** for light demo and test use in `asia-south1`. Prices change: check the [Google Cloud pricing calculator](https://cloud.google.com/products/calculator) and the Billing reports after the first day.

| Item | Light use (demo, a few testers) | Notes |
|---|---|---|
| Cloud SQL `db-f1-micro` + 10 GB SSD | US$10 – 15 | The only always-on cost in the default setup |
| Cloud Run: API, worker, portal (min 0) | US$0 – 5 | Mostly inside the free tier |
| `DEMO_MODE=1` (1 warm API instance) | about US$1.5 per day | Only on demo days |
| Gemini (Flash / Flash-Lite text and vision) | US$5 – 20 | Grows with chats and document checks |
| Gemini Live voice | US$5 – 30 | The most expensive per minute. Daily voice quota per user; kill switch |
| Cloud Storage, KMS, Secret Manager | US$1 – 3 | Small at demo volume |
| Cloud Build, Artifact Registry | US$0 – 2 | Free build minutes; old images cleaned up |
| Cloud Tasks, Scheduler, Pub/Sub, Logging, Monitoring | US$0 – 1 | Inside free tiers at this volume |
| Firebase Hosting, FCM | US$0 | Free tier |
| Phone OTP SMS (India) | a few US cents per SMS | Use Firebase test numbers while testing |
| **Total, default setup** | **about US$20 – 75 a month** | The credit lasts roughly 4 to 12 months |
| Optional: Vector Search endpoint | + about US$70 a month | Only with `ENABLE_VECTOR_SEARCH=1` |
| Optional: Agent Engine | + varies, bills while running | Delete after the demo |

**To stop almost all spending:** run `kill_switch.sh stop`, and stop the database with `gcloud sql instances patch vakriti-db --activation-policy=NEVER` (start it again with `ALWAYS`). Storage is still billed while it is stopped.

## Prototype limits

- **One API instance.** Live voice sessions and undo timers live in memory, so `vakriti-api` runs with `max-instances=1`. Raise `API_MAX_INSTANCES` only after load tests.
- **Fictional portal.** `demo-portal` is the fictional "Demo State e-Services". Real government portals are never automated. The agent only saves drafts; the citizen or operator submits and pays.
- **Illustrative rules.** The scheme rules in `Backend/app/rules/schemes/*.yaml` are for the fictional Demo State.
