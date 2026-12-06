#!/usr/bin/env bash
# One-time Google Cloud setup for Vakriti 2.0. Safe to run again: every step checks before it creates.
#
# Usage (from anywhere):
#   PROJECT_ID=my-vakriti ./Backend/infra/bootstrap.sh
#   PROJECT_ID=my-vakriti BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX BUDGET_USD=300 ./Backend/infra/bootstrap.sh
#
# Prereqs: gcloud (brew install --cask google-cloud-sdk), `gcloud auth login`, a billing account with the credit.
#
# Settings (environment variables):
#   PROJECT_ID            required
#   REGION                asia-south1 (Mumbai: data stays in India, low latency)
#   BILLING_ACCOUNT       only needed if the project is not linked to billing yet; otherwise read from the project
#   BUDGET_USD            300   budget amount; alerts at BUDGET_ALERTS_USD
#   BUDGET_ALERTS_USD     "50 150 250"
#   BUDGET_CURRENCY       USD   must match the billing account currency (use INR + INR amounts for an INR account)
#   DB_INSTANCE           vakriti-db
#   DB_TIER               db-f1-micro (smallest shared-core tier)
#   ENABLE_BIGQUERY=1     also create the BigQuery dataset `vakriti` (analytics export, voice eval table)
#   ENABLE_VECTOR_SEARCH=1  also create Firestore + an always-on Vertex AI Vector Search endpoint.
#                         COSTS ABOUT US$70 A MONTH even with no traffic. Off by default; memory stays on Postgres.
set -euo pipefail

: "${PROJECT_ID:?set PROJECT_ID, e.g. PROJECT_ID=my-vakriti ./Backend/infra/bootstrap.sh}"
REGION="${REGION:-asia-south1}"
BILLING_ACCOUNT="${BILLING_ACCOUNT:-}"
BUDGET_USD="${BUDGET_USD:-300}"
BUDGET_ALERTS_USD="${BUDGET_ALERTS_USD:-50 150 250}"
BUDGET_CURRENCY="${BUDGET_CURRENCY:-USD}"
DB_INSTANCE="${DB_INSTANCE:-vakriti-db}"
DB_TIER="${DB_TIER:-db-f1-micro}"
ENABLE_BIGQUERY="${ENABLE_BIGQUERY:-0}"
ENABLE_VECTOR_SEARCH="${ENABLE_VECTOR_SEARCH:-0}"

KEYRING="vakriti"
BUDGET_TOPIC="vakriti-budget-alerts"
TASKS_QUEUE="vakriti-jobs"
BUCKET_DOCS="${PROJECT_ID}-doc-vault"
BUCKET_POLICY="${PROJECT_ID}-policy-docs"
BUCKET_WA="${PROJECT_ID}-wa-imports"
BUCKET_PORTAL="${PROJECT_ID}-portal-uploads"

sa_email() { printf '%s@%s.iam.gserviceaccount.com' "$1" "$PROJECT_ID"; }
SA_API="$(sa_email vakriti-api)"
SA_WORKER="$(sa_email vakriti-worker)"
SA_PORTAL="$(sa_email demo-portal)"
SA_TASKS="$(sa_email vakriti-tasks)"
SA_BUILD="$(sa_email vakriti-build)"

log() { printf '\n==> %s\n' "$*"; }
warn() { printf '  WARNING: %s\n' "$*" >&2; }
# New service accounts take a while to appear in IAM: retry a few times before giving up.
retry() {
  local attempt
  for attempt in 1 2 3 4 5 6 7 8; do
    if "$@"; then return 0; fi
    echo "  retrying in 15s ($attempt/8)..."
    sleep 15
  done
  return 1
}
kms_key() { printf 'projects/%s/locations/%s/keyRings/%s/cryptoKeys/%s' "$PROJECT_ID" "$REGION" "$KEYRING" "$1"; }
rand() { openssl rand -base64 48 | tr -d '/+=\n' | cut -c1-"${1:-40}"; }
fernet_key() { openssl rand -base64 32 | tr '+/' '-_' | tr -d '\n'; }

command -v gcloud >/dev/null || { echo "gcloud is not installed: brew install --cask google-cloud-sdk" >&2; exit 1; }
command -v openssl >/dev/null || { echo "openssl is needed to generate secrets" >&2; exit 1; }
command -v curl >/dev/null || { echo "curl is needed" >&2; exit 1; }

# ------------------------------------------------------------------ project and billing
log "Project $PROJECT_ID in $REGION"
gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1 || gcloud projects create "$PROJECT_ID" --name="Vakriti"
gcloud config set project "$PROJECT_ID" >/dev/null
if [ "$(gcloud billing projects describe "$PROJECT_ID" --format='value(billingEnabled)')" != "True" ]; then
  : "${BILLING_ACCOUNT:?the project has no billing: set BILLING_ACCOUNT (see: gcloud billing accounts list)}"
  gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT"
fi
if [ -z "$BILLING_ACCOUNT" ]; then
  BILLING_ACCOUNT="$(gcloud billing projects describe "$PROJECT_ID" --format='value(billingAccountName)' | sed 's#billingAccounts/##')"
fi
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"

# ------------------------------------------------------------------ APIs
log "Enabling APIs"
# The Service Usage API accepts at most 20 services per call, so enable them in batches.
gcloud services enable \
  run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  sqladmin.googleapis.com storage.googleapis.com secretmanager.googleapis.com cloudkms.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com \
  cloudtasks.googleapis.com cloudscheduler.googleapis.com pubsub.googleapis.com \
  logging.googleapis.com monitoring.googleapis.com cloudtrace.googleapis.com
gcloud services enable \
  aiplatform.googleapis.com modelarmor.googleapis.com \
  identitytoolkit.googleapis.com firebase.googleapis.com firebasehosting.googleapis.com \
  fcm.googleapis.com fcmregistrations.googleapis.com firebaseappcheck.googleapis.com \
  playintegrity.googleapis.com recaptchaenterprise.googleapis.com \
  billingbudgets.googleapis.com cloudbilling.googleapis.com
if [ "$ENABLE_BIGQUERY" = "1" ]; then gcloud services enable bigquery.googleapis.com; fi

# Add Firebase to the Google Cloud project (needed for Auth, FCM, App Check and Hosting). Already added = fine.
log "Adding Firebase to the project (skipped if already added)"
if ! curl -fsS -H "Authorization: Bearer $(gcloud auth print-access-token)" -H "X-Goog-User-Project: ${PROJECT_ID}" \
    "https://firebase.googleapis.com/v1beta1/projects/${PROJECT_ID}" >/dev/null 2>&1; then
  curl -fsS -X POST -H "Authorization: Bearer $(gcloud auth print-access-token)" -H "Content-Type: application/json" \
    -H "X-Goog-User-Project: ${PROJECT_ID}" \
    "https://firebase.googleapis.com/v1beta1/projects/${PROJECT_ID}:addFirebase" -d '{}' >/dev/null \
    || warn "could not add Firebase automatically: open https://console.firebase.google.com and add project $PROJECT_ID"
fi

# ------------------------------------------------------------------ service accounts (one per service)
log "Service accounts"
ensure_sa() {
  gcloud iam service-accounts describe "$(sa_email "$1")" >/dev/null 2>&1 || \
    gcloud iam service-accounts create "$1" --display-name="$2"
}
ensure_sa vakriti-api "Vakriti API (Cloud Run)"
ensure_sa vakriti-worker "Vakriti worker (Cloud Run, Playwright)"
ensure_sa demo-portal "Demo State e-Services portal (Cloud Run)"
ensure_sa vakriti-tasks "Invoker for Cloud Tasks, Scheduler and budget push (OIDC)"
ensure_sa vakriti-build "Cloud Build image builder"

project_role() {
  retry gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$1" --role="$2" \
    --condition=None -q >/dev/null
}
# Project-level roles. Bucket, key and secret access is granted on each resource further down.
for role in roles/aiplatform.user roles/cloudsql.client roles/logging.logWriter roles/monitoring.metricWriter \
            roles/cloudtrace.agent roles/cloudtasks.enqueuer roles/modelarmor.user \
            roles/firebaseauth.admin roles/firebasecloudmessaging.admin; do
  project_role "$SA_API" "$role"
done
for role in roles/aiplatform.user roles/cloudsql.client roles/logging.logWriter roles/monitoring.metricWriter \
            roles/cloudtrace.agent roles/cloudtasks.enqueuer roles/firebasecloudmessaging.admin; do
  project_role "$SA_WORKER" "$role"
done
for role in roles/cloudsql.client roles/logging.logWriter roles/monitoring.metricWriter; do
  project_role "$SA_PORTAL" "$role"
done
for role in roles/artifactregistry.writer roles/logging.logWriter roles/storage.objectViewer; do
  project_role "$SA_BUILD" "$role"
done
# The API and worker create Cloud Tasks that carry an OIDC token for vakriti-tasks: they must be able to act as it.
for member in "$SA_API" "$SA_WORKER"; do
  retry gcloud iam service-accounts add-iam-policy-binding "$SA_TASKS" --member="serviceAccount:$member" \
    --role=roles/iam.serviceAccountUser -q >/dev/null
done
# Pub/Sub signs push requests (budget alert push) with vakriti-tasks.
retry gcloud iam service-accounts add-iam-policy-binding "$SA_TASKS" \
  --member="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com" \
  --role=roles/iam.serviceAccountTokenCreator -q >/dev/null || warn "Pub/Sub service agent binding failed (budget push)"
# run.invoker for vakriti-tasks is granted per service by deploy.sh, once the services exist.

# ------------------------------------------------------------------ Artifact Registry
log "Artifact Registry repository vakriti"
gcloud artifacts repositories describe vakriti --location="$REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create vakriti --repository-format=docker --location="$REGION" \
    --description="Vakriti images"
# Every deploy pushes two images (the backend one is large: it carries Chromium). Keep the 5 newest of each and
# delete the rest after 14 days, so storage does not grow with every deploy.
CLEANUP="$(mktemp)"
cat >"$CLEANUP" <<'JSON'
[{"name": "keep-newest", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 5}},
 {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"olderThan": "14d"}}]
JSON
gcloud artifacts repositories set-cleanup-policies vakriti --location="$REGION" --policy="$CLEANUP" --no-dry-run \
  >/dev/null || warn "could not set the image cleanup policy (old images will add storage cost)"
rm -f "$CLEANUP"

# ------------------------------------------------------------------ KMS
log "Cloud KMS keyring $KEYRING: doc-vault, portal-tokens, portal-jwt"
gcloud kms keyrings describe "$KEYRING" --location="$REGION" >/dev/null 2>&1 || \
  gcloud kms keyrings create "$KEYRING" --location="$REGION"
NEXT_ROTATION="$(date -u -v+90d +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d '+90 days' +%Y-%m-%dT%H:%M:%SZ)"
for key in doc-vault portal-tokens; do
  gcloud kms keys describe "$key" --keyring="$KEYRING" --location="$REGION" >/dev/null 2>&1 || \
    gcloud kms keys create "$key" --keyring="$KEYRING" --location="$REGION" --purpose=encryption \
      --rotation-period=90d --next-rotation-time="$NEXT_ROTATION"
done
gcloud kms keys describe portal-jwt --keyring="$KEYRING" --location="$REGION" >/dev/null 2>&1 || \
  gcloud kms keys create portal-jwt --keyring="$KEYRING" --location="$REGION" --purpose=asymmetric-signing \
    --default-algorithm=rsa-sign-pkcs1-2048-sha256

key_role() {
  retry gcloud kms keys add-iam-policy-binding "$1" --keyring="$KEYRING" --location="$REGION" \
    --member="serviceAccount:$2" --role="$3" -q >/dev/null
}
GCS_AGENT="$(gcloud storage service-agent --project="$PROJECT_ID" | tr -d "[:space:]")"
key_role doc-vault "$GCS_AGENT" roles/cloudkms.cryptoKeyEncrypterDecrypter
key_role portal-tokens "$SA_API" roles/cloudkms.cryptoKeyEncrypterDecrypter
key_role portal-tokens "$SA_WORKER" roles/cloudkms.cryptoKeyEncrypterDecrypter
key_role portal-jwt "$SA_PORTAL" roles/cloudkms.signerVerifier

# ------------------------------------------------------------------ Cloud Storage
log "Buckets"
ensure_bucket() {  # name [extra create flags...]
  local name="$1"; shift
  gcloud storage buckets describe "gs://$name" >/dev/null 2>&1 || \
    gcloud storage buckets create "gs://$name" --location="$REGION" --uniform-bucket-level-access \
      --public-access-prevention "$@"
}
ensure_bucket "$BUCKET_DOCS" --default-encryption-key="$(kms_key doc-vault)"
ensure_bucket "$BUCKET_POLICY"
ensure_bucket "$BUCKET_WA"
ensure_bucket "$BUCKET_PORTAL"
LIFECYCLE="$(mktemp)"
trap 'rm -f "$LIFECYCLE"' EXIT
printf '{"rule":[{"action":{"type":"Delete"},"condition":{"age":7}}]}\n' >"$LIFECYCLE"
gcloud storage buckets update "gs://$BUCKET_WA" --lifecycle-file="$LIFECYCLE" >/dev/null

bucket_role() {
  retry gcloud storage buckets add-iam-policy-binding "gs://$1" --member="serviceAccount:$2" --role="$3" -q >/dev/null
}
for b in "$BUCKET_DOCS" "$BUCKET_POLICY" "$BUCKET_WA"; do
  bucket_role "$b" "$SA_API" roles/storage.objectAdmin
  bucket_role "$b" "$SA_WORKER" roles/storage.objectAdmin
done
bucket_role "$BUCKET_PORTAL" "$SA_PORTAL" roles/storage.objectAdmin

# ------------------------------------------------------------------ Secret Manager
log "Secrets"
# Secrets with no version are placeholders you fill in later (Docs/SECRETS.md). Generated ones get a random value.
ensure_secret_empty() {
  gcloud secrets describe "$1" >/dev/null 2>&1 || gcloud secrets create "$1" --replication-policy=automatic >/dev/null
}
ensure_secret_value() {  # id value   (sets the value only when the secret is new or has no version yet)
  ensure_secret_empty "$1"
  if [ -z "$(gcloud secrets versions list "$1" --filter='state=ENABLED' --limit=1 --format='value(name)')" ]; then
    printf '%s' "$2" | gcloud secrets versions add "$1" --data-file=- >/dev/null
    echo "  generated a value for $1"
  fi
}

# Cloud SQL Postgres 16 (smallest tier) with two databases: vakriti (backend) and portal (demo portal).
log "Cloud SQL $DB_INSTANCE ($DB_TIER, Postgres 16)"
gcloud sql instances describe "$DB_INSTANCE" >/dev/null 2>&1 || \
  gcloud sql instances create "$DB_INSTANCE" --database-version=POSTGRES_16 --edition=ENTERPRISE \
    --tier="$DB_TIER" --region="$REGION" --storage-size=10GB --storage-type=SSD --availability-type=zonal
SQL_CONN="${PROJECT_ID}:${REGION}:${DB_INSTANCE}"
for db in vakriti portal; do
  gcloud sql databases describe "$db" --instance="$DB_INSTANCE" >/dev/null 2>&1 || \
    gcloud sql databases create "$db" --instance="$DB_INSTANCE"
done
ensure_db_user_and_secret() {  # user database secret-id
  ensure_secret_empty "$3"
  if [ -z "$(gcloud secrets versions list "$3" --filter='state=ENABLED' --limit=1 --format='value(name)')" ]; then
    local pass; pass="$(rand 32)"
    if gcloud sql users list --instance="$DB_INSTANCE" --format='value(name)' | grep -qx "$1"; then
      gcloud sql users set-password "$1" --instance="$DB_INSTANCE" --password="$pass" >/dev/null
    else
      gcloud sql users create "$1" --instance="$DB_INSTANCE" --password="$pass" >/dev/null
    fi
    printf 'postgresql+asyncpg://%s:%s@/%s?host=/cloudsql/%s' "$1" "$pass" "$2" "$SQL_CONN" | \
      gcloud secrets versions add "$3" --data-file=- >/dev/null
    echo "  created database user $1 and secret $3"
  fi
}
ensure_db_user_and_secret vakriti vakriti db-url
ensure_db_user_and_secret portal portal portal-db-url
# pgvector: Cloud SQL ships the `vector` extension. The migration job (deploy.sh -> infra/migrate.py) runs
# `CREATE EXTENSION IF NOT EXISTS vector` on the vakriti database before `alembic upgrade head`.

# Shared between the backend and the portal: they must hold the same value on both sides.
ensure_secret_value portal-client-secret "$(rand 40)"
ensure_secret_value portal-webhook-secret "$(rand 40)"
ensure_secret_value portal-session-secret "$(rand 48)"
# Backend.
ensure_secret_value token-encryption-key "$(fernet_key)"   # fallback only; prod uses the portal-tokens KMS key
ensure_secret_value whatsapp-verify-token "$(rand 24)"
ensure_secret_value ivr-stream-key "$(rand 32)"
# Filled in by you later (Meta WhatsApp, AI Studio, Twilio). Empty is fine: WhatsApp runs simulated, Gemini uses
# Vertex, IVR stays off.
for s in whatsapp-token whatsapp-phone-id whatsapp-app-secret gemini-api-key twilio-auth-token; do
  ensure_secret_empty "$s"
done
# Not created in the cloud on purpose: dev-jwt-secret and tasks-dev-token are LOCAL DEV ONLY.
# (Dev login is refused when VAKRITI_ENV is not local, and /tasks/* uses OIDC in the cloud.)
DEV_ONLY_SECRETS="dev-jwt-secret tasks-dev-token"

# Every other secret id the backend knows (Backend/app/security/secrets.py, SECRETS) gets at least an empty
# placeholder, so a secret added to the code later never fails with "permission denied" in the cloud.
SECRETS_PY="$(cd "$(dirname "$0")/.." && pwd)/app/security/secrets.py"
BACKEND_SECRETS=""
if [ -f "$SECRETS_PY" ]; then
  BACKEND_SECRETS="$(sed -nE 's/^[[:space:]]+"[a-z0-9_]+":[[:space:]]*\("([a-z0-9-]+)",.*/\1/p' "$SECRETS_PY" | sort -u | tr '\n' ' ')"
fi
if [ -z "$BACKEND_SECRETS" ]; then
  warn "could not read secret ids from $SECRETS_PY; using the built-in list"
  BACKEND_SECRETS="db-url gemini-api-key whatsapp-token whatsapp-phone-id portal-client-secret portal-webhook-secret
    whatsapp-app-secret whatsapp-verify-token token-encryption-key ivr-stream-key twilio-auth-token"
fi
API_SECRETS=""
for s in $BACKEND_SECRETS; do
  case " $DEV_ONLY_SECRETS " in *" $s "*) continue ;; esac
  ensure_secret_empty "$s"
  API_SECRETS="$API_SECRETS $s"
done

secret_role() {
  retry gcloud secrets add-iam-policy-binding "$1" --member="serviceAccount:$2" \
    --role=roles/secretmanager.secretAccessor -q >/dev/null
}
# The API, the worker and the migrate job (runs as vakriti-api) read these straight from Secret Manager.
for s in $API_SECRETS; do
  secret_role "$s" "$SA_API"
  secret_role "$s" "$SA_WORKER"
done
for s in portal-db-url portal-client-secret portal-webhook-secret portal-session-secret; do
  secret_role "$s" "$SA_PORTAL"
done

# ------------------------------------------------------------------ Cloud Tasks
log "Cloud Tasks queue $TASKS_QUEUE"
gcloud tasks queues describe "$TASKS_QUEUE" --location="$REGION" >/dev/null 2>&1 || \
  gcloud tasks queues create "$TASKS_QUEUE" --location="$REGION" \
    --max-attempts=3 --max-concurrent-dispatches=4 --max-dispatches-per-second=2 --min-backoff=10s

# ------------------------------------------------------------------ budget + Pub/Sub budget topic
log "Budget ${BUDGET_USD} ${BUDGET_CURRENCY} with alerts at ${BUDGET_ALERTS_USD}"
gcloud pubsub topics describe "$BUDGET_TOPIC" >/dev/null 2>&1 || gcloud pubsub topics create "$BUDGET_TOPIC"
# Cloud Billing publishes budget notifications to the topic through this service account.
retry gcloud pubsub topics add-iam-policy-binding "$BUDGET_TOPIC" \
  --member="serviceAccount:billing-budget-alert@system.gserviceaccount.com" --role=roles/pubsub.publisher -q \
  >/dev/null || warn "could not grant the billing publisher on $BUDGET_TOPIC (the budget may still publish)"
if [ -z "$BILLING_ACCOUNT" ]; then
  warn "no billing account found: budget not created"
elif [ -n "$(gcloud billing budgets list --billing-account="$BILLING_ACCOUNT" \
            --filter='displayName=vakriti-budget' --format='value(name)' 2>/dev/null)" ]; then
  echo "  budget vakriti-budget already exists"
else
  THRESHOLDS=()
  for amount in $BUDGET_ALERTS_USD; do
    THRESHOLDS+=(--threshold-rule="percent=$(awk -v a="$amount" -v b="$BUDGET_USD" 'BEGIN{printf "%.4f", a/b}')")
  done
  THRESHOLDS+=(--threshold-rule=percent=1.0)
  gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" --display-name=vakriti-budget \
    --budget-amount="${BUDGET_USD}${BUDGET_CURRENCY}" --filter-projects="projects/${PROJECT_ID}" \
    "${THRESHOLDS[@]}" --notifications-rule-pubsub-topic="projects/${PROJECT_ID}/topics/${BUDGET_TOPIC}" \
    || warn "budget not created (is the billing account currency ${BUDGET_CURRENCY}? set BUDGET_CURRENCY/BUDGET_USD)"
fi

# ------------------------------------------------------------------ optional: BigQuery
if [ "$ENABLE_BIGQUERY" = "1" ]; then
  log "BigQuery dataset vakriti (optional analytics)"
  bq --location="$REGION" mk -f --dataset "${PROJECT_ID}:vakriti" >/dev/null 2>&1 || true
  bq mk -f --table "${PROJECT_ID}:vakriti.voice_eval" \
    id:STRING,lang:STRING,cond:STRING,heard:STRING,facts:STRING,first_audio_ms:INTEGER,extract_ms:INTEGER,tool_calls:INTEGER,n:INTEGER,correct:INTEGER,fallbacks:INTEGER,detail:STRING \
    >/dev/null 2>&1 || true
  for member in "$SA_API" "$SA_WORKER"; do
    project_role "$member" roles/bigquery.jobUser
    project_role "$member" roles/bigquery.dataEditor
  done
fi

# ------------------------------------------------------------------ optional: Firestore + Vector Search (COSTLY)
if [ "$ENABLE_VECTOR_SEARCH" = "1" ]; then
  warn "ENABLE_VECTOR_SEARCH=1: the Vector Search endpoint runs all the time, about US\$70 a month."
  warn "That is roughly a quarter of the US\$300 credit every month. Undeploy it when you do not need it."
  gcloud services enable firestore.googleapis.com
  for member in "$SA_API" "$SA_WORKER"; do project_role "$member" roles/datastore.user; done
  gcloud firestore databases describe --database="(default)" >/dev/null 2>&1 || \
    gcloud firestore databases create --database="(default)" --location="$REGION" --type=firestore-native
  for fields in "case_id" "agent" "agent action" "case_id agent"; do
    args=(); for f in $fields; do args+=(--field-config="field-path=$f,order=ascending"); done
    gcloud firestore indexes composite create --database="(default)" --collection-group=memory_episodic \
      "${args[@]}" --field-config=field-path=ts,order=descending --async >/dev/null 2>&1 || true
  done
  VECTOR_REGION="${VECTOR_REGION:-$REGION}"
  INDEX="$(gcloud ai indexes list --region="$VECTOR_REGION" --filter="displayName=vakriti-semantic" --format='value(name)' 2>/dev/null)"
  if [ -z "$INDEX" ]; then
    META="$(mktemp)"
    cat >"$META" <<'JSON'
{"config": {"dimensions": 768, "approximateNeighborsCount": 20, "distanceMeasureType": "DOT_PRODUCT_DISTANCE",
            "featureNormType": "UNIT_L2_NORM", "shardSize": "SHARD_SIZE_SMALL",
            "algorithmConfig": {"treeAhConfig": {"leafNodeEmbeddingCount": 500}}}}
JSON
    gcloud ai indexes create --display-name=vakriti-semantic --region="$VECTOR_REGION" \
      --metadata-file="$META" --index-update-method=stream_update
    rm -f "$META"
    INDEX="$(gcloud ai indexes list --region="$VECTOR_REGION" --filter="displayName=vakriti-semantic" --format='value(name)')"
  fi
  ENDPOINT="$(gcloud ai index-endpoints list --region="$VECTOR_REGION" --filter="displayName=vakriti-semantic-endpoint" --format='value(name)' 2>/dev/null)"
  if [ -z "$ENDPOINT" ]; then
    gcloud ai index-endpoints create --display-name=vakriti-semantic-endpoint --region="$VECTOR_REGION" --public-endpoint-enabled
    ENDPOINT="$(gcloud ai index-endpoints list --region="$VECTOR_REGION" --filter="displayName=vakriti-semantic-endpoint" --format='value(name)')"
  fi
  if ! gcloud ai index-endpoints describe "$ENDPOINT" --region="$VECTOR_REGION" --format='value(deployedIndexes.id)' | grep -q vakriti_semantic; then
    echo "Deploying the vector index (20-40 minutes)..."
    gcloud ai index-endpoints deploy-index "$ENDPOINT" --region="$VECTOR_REGION" --index="$INDEX" \
      --deployed-index-id=vakriti_semantic --display-name=vakriti-semantic \
      --machine-type=e2-standard-2 --min-replica-count=1 --max-replica-count=1 || true
  fi
fi

# ------------------------------------------------------------------ done
cat <<MSG

Bootstrap done for $PROJECT_ID ($REGION).
  Service accounts : vakriti-api, vakriti-worker, demo-portal, vakriti-tasks, vakriti-build
  KMS keys         : $(kms_key doc-vault)
                     $(kms_key portal-tokens)
                     $(kms_key portal-jwt)  (asymmetric, RSA 2048)
  Buckets          : gs://$BUCKET_DOCS (CMEK), gs://$BUCKET_POLICY, gs://$BUCKET_WA (7-day delete), gs://$BUCKET_PORTAL
  Cloud SQL        : $SQL_CONN  databases vakriti + portal  (secrets db-url, portal-db-url)
  Cloud Tasks      : $TASKS_QUEUE    Budget topic: $BUDGET_TOPIC
  Vector Search    : $( [ "$ENABLE_VECTOR_SEARCH" = "1" ] && echo "ON (about US\$70/month)" || echo "off (memory stays on Postgres)" )

Next steps you must do by hand (details in Docs/DEPLOY.md):
  1. Firebase console (https://console.firebase.google.com/project/$PROJECT_ID):
     - Authentication > Sign-in method: enable Phone, and Email/Password.
     - Authentication > Settings > SMS region policy: allow India (IN) only.
     - Authentication > Sign-in method > Advanced: enable multi-factor auth (SMS) for staff accounts.
     - App Check: register the Android app with Play Integrity, and the web app with reCAPTCHA Enterprise.
     - Project settings > Your apps: add the Android app (package in.demo.vakriti) and download
       google-services.json (keep it out of git; store it as an EAS file secret).
     - Project settings > Your apps: add a Web app and copy its config into Frontend/.env.production (VITE_FIREBASE_*).
  2. Meta WhatsApp Business: verify the business, create the templates application_status_update and
     application_query_raised, then fill the secrets:
       printf '%s' "\$TOKEN" | gcloud secrets versions add whatsapp-token --data-file=-
       (same for whatsapp-phone-id and whatsapp-app-secret)
  3. Optional: a Model Armor template, then set MODEL_ARMOR_TEMPLATE when you run deploy.sh.
  4. Deploy: PROJECT_ID=$PROJECT_ID ./Backend/infra/deploy.sh
  5. Create the first platform_admin (command printed at the end of deploy.sh).
MSG
