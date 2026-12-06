#!/usr/bin/env bash
# Build and deploy Vakriti 2.0 to Google Cloud. Run bootstrap.sh once first.
#
#   PROJECT_ID=my-vakriti ./Backend/infra/deploy.sh
#   PROJECT_ID=my-vakriti DEMO_MODE=1 ./Backend/infra/deploy.sh      # keep one warm API instance for a live demo
#
# What it does, in order:
#   1. builds the backend and portal images with Cloud Build (a clean copy of the repo is uploaded)
#   2. runs database migrations as the Cloud Run Job vakriti-migrate (pgvector + alembic upgrade head)
#   3. deploys vakriti-worker (internal only, called by Cloud Tasks / Scheduler with OIDC),
#      vakriti-api (public, Firebase auth) and demo-portal (public)
#   4. creates Cloud Scheduler jobs for /tasks/track, /tasks/retention and /tasks/abuse-scan on the worker (OIDC), and
#      a Pub/Sub push subscription that sends budget alerts to vakriti-api /tasks/budget-alert (OIDC; the backend
#      pauses live voice once actual spend reaches VAKRITI_BUDGET_KILL_THRESHOLD of the budget)
#   5. builds the web app and deploys it to Firebase Hosting
#   6. adds uptime checks and a log exclusion for request bodies
#
# Settings (environment variables):
#   PROJECT_ID          required
#   REGION              asia-south1
#   AI_REGION           us-central1  Gemini Live region (check for an India region; disclose the transfer under DPDP)
#   DB_INSTANCE         vakriti-db
#   DEMO_MODE=1         vakriti-api min-instances 1 (about US$1.5 a day, ~US$45/month, while on); default 0 = scale to zero
#   API_MAX_INSTANCES   1   (live voice sessions and undo timers are per instance; raise only after load tests)
#   IMAGE_TAG           reuse already-built images with this tag and skip the build
#   SKIP_WEB=1          do not build/deploy the web app
#   WEB_API_MODE        direct (default: the web app calls the API URL; CORS allows the web origins)
#                       | rewrite (same-origin /api via the Hosting rewrite in firebase.json; Hosting cuts requests at
#                         60 s and may buffer streamed chat replies, so direct is the safer default)
#   WEB_URL             https://<PROJECT_ID>.web.app   the web app address (portal-link return address)
#   EXTRA_ORIGINS       extra comma-separated CORS origins (e.g. a custom domain; then also set WEB_URL)
#   APPCHECK_ENFORCE    false until App Check is set up in Firebase; then true
#   KILL_SWITCH         false  (true pauses live voice; see kill_switch.sh to flip it without a redeploy)
#   MODEL_ARMOR_TEMPLATE, ANALYTICS_DATASET, LITE_MODEL, WHATSAPP_WABA_ID   optional, passed to the backend
#   AGENT_ENGINE        optional Agent Engine resource name from agent_engine_deploy.py (lessons go to its Memory Bank)
#   ENABLE_ABUSE_SCAN   auto (default: on when Backend/app serves /tasks/abuse-scan) | 1 | 0   hourly abuse scan
#   ENABLE_BUDGET_PUSH  auto (default: on when Backend/app serves /tasks/budget-alert) | 1 | 0  budget -> kill switch
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID, e.g. PROJECT_ID=my-vakriti ./Backend/infra/deploy.sh}"
REGION="${REGION:-asia-south1}"
AI_REGION="${AI_REGION:-us-central1}"
DB_INSTANCE="${DB_INSTANCE:-vakriti-db}"
DEMO_MODE="${DEMO_MODE:-0}"
API_MAX_INSTANCES="${API_MAX_INSTANCES:-1}"
IMAGE_TAG="${IMAGE_TAG:-}"
SKIP_WEB="${SKIP_WEB:-0}"
WEB_API_MODE="${WEB_API_MODE:-direct}"
EXTRA_ORIGINS="${EXTRA_ORIGINS:-}"
APPCHECK_ENFORCE="${APPCHECK_ENFORCE:-false}"
KILL_SWITCH="${KILL_SWITCH:-false}"
ENABLE_ABUSE_SCAN="${ENABLE_ABUSE_SCAN:-auto}"
ENABLE_BUDGET_PUSH="${ENABLE_BUDGET_PUSH:-auto}"

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
REPO="${REGION}-docker.pkg.dev/${PROJECT_ID}/vakriti"
KEYRING="vakriti"
TASKS_QUEUE="vakriti-jobs"
BUDGET_TOPIC="vakriti-budget-alerts"
SA_API="vakriti-api@${PROJECT_ID}.iam.gserviceaccount.com"
SA_WORKER="vakriti-worker@${PROJECT_ID}.iam.gserviceaccount.com"
SA_PORTAL="demo-portal@${PROJECT_ID}.iam.gserviceaccount.com"
SA_TASKS="vakriti-tasks@${PROJECT_ID}.iam.gserviceaccount.com"
SA_BUILD="vakriti-build@${PROJECT_ID}.iam.gserviceaccount.com"
SQL_CONN="${PROJECT_ID}:${REGION}:${DB_INSTANCE}"
KMS="projects/${PROJECT_ID}/locations/${REGION}/keyRings/${KEYRING}/cryptoKeys"

log() { printf '\n==> %s\n' "$*"; }
warn() { printf '  WARNING: %s\n' "$*" >&2; }
command -v gcloud >/dev/null || { echo "gcloud is not installed" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

gcloud config set project "$PROJECT_ID" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
# Cloud Run service URLs are predictable, so every service can be told the others' URLs in one pass.
run_url() { printf 'https://%s-%s.%s.run.app' "$1" "$PROJECT_NUMBER" "$REGION"; }
API_URL="$(run_url vakriti-api)"
WORKER_URL="$(run_url vakriti-worker)"
PORTAL_URL="$(run_url demo-portal)"
WEB_ORIGINS="https://${PROJECT_ID}.web.app,https://${PROJECT_ID}.firebaseapp.com"
ALLOWED_ORIGINS="${WEB_ORIGINS}${EXTRA_ORIGINS:+,${EXTRA_ORIGINS}}"
WEB_URL="${WEB_URL:-https://${PROJECT_ID}.web.app}"
WEB_URL="${WEB_URL%/}"
# Portal linking: the web app asks the portal to send the user back to <web>/portal-linked. The backend accepts that
# address (VAKRITI_PORTAL_REDIRECT_URI) plus vakriti://portal-linked for the mobile app; the portal must list it too.
WEB_REDIRECT_URI="${WEB_URL}/portal-linked"

# Optional task endpoints are wired only when the backend code being deployed actually serves them.
backend_serves() { grep -rqs --include='*.py' -- "\"$1\"" "$ROOT/Backend/app"; }
resolve_toggle() {  # value path
  case "$1" in
    1|true|yes) echo 1 ;;
    auto) if backend_serves "$2"; then echo 1; else echo 0; fi ;;
    *) echo 0 ;;
  esac
}
ENABLE_ABUSE_SCAN="$(resolve_toggle "$ENABLE_ABUSE_SCAN" /tasks/abuse-scan)"
ENABLE_BUDGET_PUSH="$(resolve_toggle "$ENABLE_BUDGET_PUSH" /tasks/budget-alert)"

# ------------------------------------------------------------------ 1. images
if [ -n "$IMAGE_TAG" ]; then
  TAG="$IMAGE_TAG"
  log "Using existing images with tag $TAG"
else
  TAG="$(date +%Y%m%d-%H%M%S)"
  log "Building images (tag $TAG) with Cloud Build"
  # Upload only what the Dockerfiles need: no virtualenvs, node_modules, local databases, uploads or keys.
  CTX="$WORK/context"
  mkdir -p "$CTX"
  (cd "$ROOT" && tar -cf - \
      --exclude='.venv' --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.ruff_cache' \
      --exclude='*.db' --exclude='*.db-journal' --exclude='.env' --exclude='.env.secrets.local' \
      --exclude='Backend/vault' --exclude='Backend/evals' --exclude='Backend/tests' --exclude='Backend/portal-mock' \
      --exclude='Portal/uploads' --exclude='Portal/.keys' --exclude='Portal/tests' --exclude='*.pem' \
      Backend/pyproject.toml Backend/uv.lock Backend/alembic.ini Backend/app Backend/src Backend/migrations \
      Backend/infra Portal/pyproject.toml Portal/uv.lock Portal/portal) | (cd "$CTX" && tar -xf -)
  BUILD_SA_ARGS=()
  if gcloud iam service-accounts describe "$SA_BUILD" >/dev/null 2>&1; then
    BUILD_SA_ARGS=(--service-account="projects/${PROJECT_ID}/serviceAccounts/${SA_BUILD}")
  fi
  gcloud builds submit "$CTX" --region="$REGION" --config="$CTX/Backend/infra/cloudbuild.yaml" \
    --substitutions="_REPO=${REPO},_TAG=${TAG}" ${BUILD_SA_ARGS[@]+"${BUILD_SA_ARGS[@]}"}
fi
BACKEND_IMAGE="${REPO}/backend:${TAG}"
PORTAL_IMAGE="${REPO}/portal:${TAG}"

# ------------------------------------------------------------------ env files (YAML, so commas in values are safe)
# The backend reads its secrets straight from Secret Manager (VAKRITI_SECRETS_BACKEND=gcp, ids in
# Backend/app/security/secrets.py), so no backend secret is mounted as an env var. The portal has no Secret Manager
# client, so its secrets are mounted below with --set-secrets.
backend_env() {  # same settings for vakriti-api, vakriti-worker and the migrate job
  cat <<YAML
VAKRITI_ENV: "prod"
VAKRITI_AUTH_MODE: "firebase"
VAKRITI_SECRETS_BACKEND: "gcp"
VAKRITI_GCP_PROJECT: "${PROJECT_ID}"
VAKRITI_GCP_PROJECT_NUMBER: "${PROJECT_NUMBER}"
VAKRITI_GCP_REGION: "${REGION}"
VAKRITI_USE_VERTEX: "true"
VAKRITI_GCP_LOCATION: "global"
VAKRITI_GCP_LIVE_LOCATION: "${AI_REGION}"
VAKRITI_FAKE_LLM: "false"
VAKRITI_LITE_MODEL: "${LITE_MODEL:-}"
VAKRITI_MODEL_ARMOR_TEMPLATE: "${MODEL_ARMOR_TEMPLATE:-}"
VAKRITI_MEMORY_BACKEND: "local"
VAKRITI_AGENT_ENGINE: "${AGENT_ENGINE:-}"
VAKRITI_ALLOWED_ORIGINS: "${ALLOWED_ORIGINS}"
VAKRITI_PUBLIC_API_URL: "${API_URL}"
VAKRITI_FIREBASE_PROJECT_ID: "${PROJECT_ID}"
VAKRITI_APPCHECK_ENFORCE: "${APPCHECK_ENFORCE}"
VAKRITI_DOC_VAULT_BUCKET: "${PROJECT_ID}-doc-vault"
VAKRITI_BUCKET_DOCS: "${PROJECT_ID}-doc-vault"
VAKRITI_BUCKET_POLICY: "${PROJECT_ID}-policy-docs"
VAKRITI_BUCKET_WA: "${PROJECT_ID}-wa-imports"
VAKRITI_PORTAL_BASE_URL: "${PORTAL_URL}"
VAKRITI_PORTAL_REDIRECT_URI: "${WEB_REDIRECT_URI}"
VAKRITI_PORTAL_MODE: "draft"
VAKRITI_TOKEN_KMS_KEY: "${KMS}/portal-tokens"
VAKRITI_WORKER_URL: "${WORKER_URL}"
VAKRITI_WORKER_MODE: "cloud_tasks"
VAKRITI_TASKS_QUEUE: "${TASKS_QUEUE}"
VAKRITI_TASKS_LOCATION: "${REGION}"
VAKRITI_TASKS_SA: "${SA_TASKS}"
VAKRITI_WHATSAPP_WABA_ID: "${WHATSAPP_WABA_ID:-}"
VAKRITI_ANALYTICS_DATASET: "${ANALYTICS_DATASET:-}"
VAKRITI_KILL_SWITCH: "${KILL_SWITCH}"
YAML
}
backend_env >"$WORK/backend.yaml"
cat >"$WORK/portal.yaml" <<YAML
PORTAL_ENV: "prod"
PORTAL_BASE_URL: "${PORTAL_URL}"
PORTAL_BUCKET: "${PROJECT_ID}-portal-uploads"
PORTAL_JWT_KMS_KEY: "${KMS}/portal-jwt/cryptoKeyVersions/1"
PORTAL_DEV_OTP: "true"
PORTAL_VAKRITI_WEBHOOK_URL: "${API_URL}/webhooks/portal"
PORTAL_EXTRA_REDIRECTS: "${WEB_REDIRECT_URI},https://${PROJECT_ID}.web.app/portal-linked,https://${PROJECT_ID}.firebaseapp.com/portal-linked"
YAML

# ------------------------------------------------------------------ 2. migrations (Cloud Run Job)
log "Database migrations (Cloud Run Job vakriti-migrate)"
gcloud run jobs deploy vakriti-migrate --image="$BACKEND_IMAGE" --region="$REGION" \
  --service-account="$SA_API" --set-cloudsql-instances="$SQL_CONN" --env-vars-file="$WORK/backend.yaml" \
  --command=python --args=infra/migrate.py --tasks=1 --max-retries=1 --task-timeout=600s --memory=1Gi
gcloud run jobs execute vakriti-migrate --region="$REGION" --wait

# ------------------------------------------------------------------ 3. services
log "vakriti-worker (internal only)"
gcloud run deploy vakriti-worker --image="$BACKEND_IMAGE" --region="$REGION" --service-account="$SA_WORKER" \
  --no-allow-unauthenticated --ingress=internal --execution-environment=gen2 \
  --min-instances=0 --max-instances=2 --concurrency=2 --cpu=2 --memory=2Gi --timeout=900 \
  --add-cloudsql-instances="$SQL_CONN" --env-vars-file="$WORK/backend.yaml" \
  --command=uvicorn --args="app.main:app,--host,0.0.0.0,--port,8080,--proxy-headers,--forwarded-allow-ips,*,--timeout-keep-alive,30"

log "vakriti-api (public; Firebase auth in the app)"
if [ "$DEMO_MODE" = "1" ]; then
  API_SCALE=(--min-instances=1 --session-affinity --no-cpu-throttling)
  warn "DEMO_MODE=1: one API instance stays warm and is billed all the time. Redeploy without it after the demo."
else
  API_SCALE=(--min-instances=0 --no-session-affinity --cpu-throttling)
fi
gcloud run deploy vakriti-api --image="$BACKEND_IMAGE" --region="$REGION" --service-account="$SA_API" \
  --allow-unauthenticated --ingress=all --execution-environment=gen2 \
  "${API_SCALE[@]}" --max-instances="$API_MAX_INSTANCES" --concurrency=40 --cpu=1 --memory=1Gi --timeout=3600 \
  --add-cloudsql-instances="$SQL_CONN" --env-vars-file="$WORK/backend.yaml"

log "demo-portal (public, fictional Demo State e-Services)"
gcloud run deploy demo-portal --image="$PORTAL_IMAGE" --region="$REGION" --service-account="$SA_PORTAL" \
  --allow-unauthenticated --ingress=all --min-instances=0 --max-instances=2 --cpu=1 --memory=512Mi \
  --add-cloudsql-instances="$SQL_CONN" --env-vars-file="$WORK/portal.yaml" \
  --set-secrets="PORTAL_DATABASE_URL=portal-db-url:latest,PORTAL_SESSION_SECRET=portal-session-secret:latest,PORTAL_CLIENT_SECRET=portal-client-secret:latest,PORTAL_WEBHOOK_SECRET=portal-webhook-secret:latest"

# vakriti-tasks is the only identity that may call the worker, and the identity Scheduler uses on /tasks/*.
for svc in vakriti-worker vakriti-api; do
  gcloud run services add-iam-policy-binding "$svc" --region="$REGION" \
    --member="serviceAccount:${SA_TASKS}" --role=roles/run.invoker -q >/dev/null
done

# ------------------------------------------------------------------ 4. scheduled tasks (OIDC)
log "Cloud Scheduler jobs"
schedule() {  # name cron path
  local args=(--location="$REGION" --schedule="$2" --time-zone="Asia/Kolkata" --uri="${WORKER_URL}$3"
              --http-method=POST --message-body='{}' --attempt-deadline=600s
              --oidc-service-account-email="$SA_TASKS" --oidc-token-audience="$WORKER_URL")
  if gcloud scheduler jobs describe "$1" --location="$REGION" >/dev/null 2>&1; then
    gcloud scheduler jobs update http "$1" "${args[@]}" --update-headers="Content-Type=application/json" >/dev/null
  else
    gcloud scheduler jobs create http "$1" "${args[@]}" --headers="Content-Type=application/json" >/dev/null
  fi
  echo "  $1: $2 -> $3"
}
schedule vakriti-track "0 9 * * *" /tasks/track          # daily: portal status polling + prototype tracker
schedule vakriti-retention "30 2 * * *" /tasks/retention  # daily: delete documents past retention
if [ -n "${ANALYTICS_DATASET:-}" ]; then
  schedule vakriti-export "0 * * * *" /tasks/export       # hourly BigQuery export (only with a dataset)
fi
if [ "$ENABLE_ABUSE_SCAN" = "1" ]; then
  schedule vakriti-abuse-scan "15 * * * *" /tasks/abuse-scan   # hourly: abuse and fraud patterns
else
  warn "/tasks/abuse-scan not scheduled (the backend does not serve it, or ENABLE_ABUSE_SCAN=0)"
fi

# Budget kill switch (no Cloud Function): Pub/Sub pushes budget alerts with OIDC to vakriti-api, because the switch
# the backend flips is held in the process that serves live voice. It resets when that instance restarts, but Cloud
# Billing re-sends the notification several times a day, so it comes back on. For a switch that survives restarts
# use kill_switch.sh on (VAKRITI_KILL_SWITCH=true on a new revision).
if [ "$ENABLE_BUDGET_PUSH" = "1" ]; then
  log "Budget alerts -> ${API_URL}/tasks/budget-alert (Pub/Sub push, OIDC)"
  push_args=(--push-endpoint="${API_URL}/tasks/budget-alert" --push-auth-service-account="$SA_TASKS"
             --push-auth-token-audience="$API_URL")
  if gcloud pubsub subscriptions describe vakriti-budget-push >/dev/null 2>&1; then
    gcloud pubsub subscriptions update vakriti-budget-push "${push_args[@]}" >/dev/null
  else
    gcloud pubsub subscriptions create vakriti-budget-push --topic="$BUDGET_TOPIC" "${push_args[@]}" \
      --ack-deadline=60 --message-retention-duration=1d >/dev/null
  fi
else
  warn "budget alerts are e-mail only (the backend does not serve /tasks/budget-alert, or ENABLE_BUDGET_PUSH=0)"
fi

# ------------------------------------------------------------------ 5. web app on Firebase Hosting
if [ "$SKIP_WEB" != "1" ]; then
  log "Web app -> Firebase Hosting"
  if [ "$WEB_API_MODE" = "rewrite" ] && [ "$REGION" != "asia-south1" ]; then
    warn "firebase.json rewrites /api/** to vakriti-api in asia-south1; REGION is $REGION, so using direct mode"
    WEB_API_MODE=direct
  fi
  if [ "$WEB_API_MODE" = "rewrite" ]; then WEB_API_URL=""; else WEB_API_URL="$API_URL"; fi
  if [ -z "${VITE_FIREBASE_API_KEY:-}" ] && ! grep -qs '^VITE_FIREBASE_API_KEY=.' "$ROOT/Frontend/.env.production"; then
    warn "VITE_FIREBASE_API_KEY is empty: staff cannot sign in (dev login is off in prod)."
    warn "Put the Firebase web config in Frontend/.env.production or export VITE_FIREBASE_* before deploy."
  fi
  (cd "$ROOT/Frontend" && npm ci --no-audit --no-fund && \
    VITE_MOCK_API=false VITE_USE_AUTH_EMULATOR=false VITE_API_URL="$WEB_API_URL" \
    VITE_WS_URL="wss://${API_URL#https://}" VITE_PORTAL_URL="$PORTAL_URL" VITE_PORTAL_REDIRECT_URI="$WEB_REDIRECT_URI" \
    VITE_FIREBASE_PROJECT_ID="${VITE_FIREBASE_PROJECT_ID:-$PROJECT_ID}" npm run build)
  # Values set here beat Frontend/.env and .env.production (Vite gives the shell environment priority).
  # WebSockets cannot go through Hosting, so VITE_WS_URL always points straight at the API.
  (cd "$ROOT" && npx --yes firebase-tools@latest deploy --only hosting --project "$PROJECT_ID" --non-interactive)
fi

# ------------------------------------------------------------------ 6. uptime checks + log exclusion
log "Uptime checks"
uptime_check() {  # name url
  local host="${2#https://}"
  if [ -z "$(gcloud monitoring uptime list-configs --filter="displayName=$1" --format='value(name)' 2>/dev/null)" ]; then
    gcloud monitoring uptime create "$1" --resource-type=uptime-url \
      --resource-labels="host=${host},project_id=${PROJECT_ID}" --path=/healthz --protocol=https \
      --period=15 --timeout=10 >/dev/null || warn "uptime check $1 not created"
  fi
}
uptime_check vakriti-api-healthz "$API_URL"
uptime_check demo-portal-healthz "$PORTAL_URL"

log "Log exclusion: request bodies"
# Cloud Run request logs never contain bodies. This drops any application log line that carries one, so form
# data and chat text are not stored in Cloud Logging. Aadhaar/phone masking in the app stays the first defence.
if ! gcloud logging sinks describe _Default --format='value(exclusions.name)' 2>/dev/null | grep -q vakriti-request-bodies; then
  gcloud logging sinks update _Default --add-exclusion=name=vakriti-request-bodies,filter='resource.type="cloud_run_revision" AND (jsonPayload.request_body:* OR jsonPayload.body:* OR jsonPayload.form:* OR jsonPayload.headers.authorization:*)' \
    >/dev/null || warn "log exclusion not created"
fi

cat <<MSG

Deployed (images tag $TAG).
  API      : $API_URL          (WebSockets: wss://${API_URL#https://}/ws/...)
  Worker   : $WORKER_URL       (internal only; Cloud Tasks queue $TASKS_QUEUE)
  Portal   : $PORTAL_URL       (fictional Demo State e-Services; demo OTP is shown on screen)
  Web app  : https://${PROJECT_ID}.web.app
  Webhooks : ${API_URL}/webhooks/whatsapp   (set this in Meta; verify token is the whatsapp-verify-token secret)
             ${API_URL}/webhooks/portal     (already set on the portal)
  Min instances: API $( [ "$DEMO_MODE" = "1" ] && echo "1 (DEMO_MODE)" || echo "0" ), worker 0, portal 0.
  App Check enforced: $APPCHECK_ENFORCE    Kill switch: $KILL_SWITCH
  Abuse scan scheduled: $( [ "$ENABLE_ABUSE_SCAN" = "1" ] && echo yes || echo no )    Budget push: $( [ "$ENABLE_BUDGET_PUSH" = "1" ] && echo yes || echo no )

Next (Docs/DEPLOY.md):
  - first platform_admin (once):
      gcloud run jobs execute vakriti-migrate --region=$REGION --wait --args=infra/create_admin.py,--email=YOU@EXAMPLE.ORG
    then set its password in the Firebase console (Authentication > Users > Reset password).
  - optional: register the officer agent (infra/agent_engine_deploy.py) in Gemini Enterprise.
MSG
