#!/usr/bin/env bash
# One-time Google Cloud setup for the Vakriti prototype. Idempotent where possible.
# Prereqs: gcloud installed (brew install --cask google-cloud-sdk), coupon redeemed on a billing account.
# Usage: PROJECT_ID=vakriti-proto BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX ./Backend/infra/bootstrap.sh
set -euo pipefail
: "${PROJECT_ID:?set PROJECT_ID}"
: "${BILLING_ACCOUNT:?set BILLING_ACCOUNT (gcloud billing accounts list)}"
REGION="${REGION:-asia-south1}"          # Mumbai: data residency + lowest latency to TN users
AI_REGION="${AI_REGION:-us-central1}"    # Vertex AI Live / native-audio availability
DB_INSTANCE="${DB_INSTANCE:-vakriti-db}"
BUCKET="${BUCKET:-${PROJECT_ID}-doc-vault}"
SA="vakriti-run@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1 || gcloud projects create "$PROJECT_ID" --name="Vakriti"
gcloud config set project "$PROJECT_ID"
gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT"

gcloud services enable \
  aiplatform.googleapis.com run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  sqladmin.googleapis.com storage.googleapis.com cloudkms.googleapis.com dlp.googleapis.com \
  secretmanager.googleapis.com pubsub.googleapis.com cloudscheduler.googleapis.com cloudtrace.googleapis.com \
  logging.googleapis.com bigquery.googleapis.com discoveryengine.googleapis.com billingbudgets.googleapis.com

# Budget alerts at 50/80/100% so the hackathon credits are never exceeded silently.
gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" --display-name="vakriti-credits" \
  --budget-amount="${BUDGET_INR:-25000}INR" --filter-projects="projects/${PROJECT_ID}" \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.8 --threshold-rule=percent=1.0 || true

# Service account for Cloud Run (least privilege).
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create vakriti-run --display-name="Vakriti Cloud Run"
for role in roles/aiplatform.user roles/cloudsql.client roles/storage.objectAdmin roles/secretmanager.secretAccessor \
            roles/cloudtrace.agent roles/logging.logWriter roles/dlp.user roles/bigquery.dataEditor roles/pubsub.subscriber; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$SA" --role="$role" --condition=None -q >/dev/null
done

gcloud artifacts repositories describe vakriti --location="$REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create vakriti --repository-format=docker --location="$REGION"

# KMS key (CMEK) for the document vault.
gcloud kms keyrings describe vakriti --location="$REGION" >/dev/null 2>&1 || gcloud kms keyrings create vakriti --location="$REGION"
gcloud kms keys describe doc-vault --keyring=vakriti --location="$REGION" >/dev/null 2>&1 || \
  gcloud kms keys create doc-vault --keyring=vakriti --location="$REGION" --purpose=encryption --rotation-period=90d \
    --next-rotation-time="$(date -u -v+90d +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d '+90 days' +%Y-%m-%dT%H:%M:%SZ)"
GCS_SA="$(gcloud storage service-agent --project="$PROJECT_ID")"
gcloud kms keys add-iam-policy-binding doc-vault --keyring=vakriti --location="$REGION" \
  --member="serviceAccount:${GCS_SA}" --role=roles/cloudkms.cryptoKeyEncrypterDecrypter -q >/dev/null
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access \
    --default-encryption-key="projects/${PROJECT_ID}/locations/${REGION}/keyRings/vakriti/cryptoKeys/doc-vault"

# Cloud SQL Postgres (smallest tier for the prototype).
gcloud sql instances describe "$DB_INSTANCE" >/dev/null 2>&1 || \
  gcloud sql instances create "$DB_INSTANCE" --database-version=POSTGRES_16 --edition=ENTERPRISE \
    --tier=db-f1-micro --region="$REGION" --storage-size=10GB
gcloud sql databases describe vakriti --instance="$DB_INSTANCE" >/dev/null 2>&1 || gcloud sql databases create vakriti --instance="$DB_INSTANCE"
if ! gcloud secrets describe db-url >/dev/null 2>&1; then
  DB_PASS="$(openssl rand -base64 24 | tr -d '/+=')"
  gcloud sql users create vakriti --instance="$DB_INSTANCE" --password="$DB_PASS"
  printf 'postgresql+asyncpg://vakriti:%s@/vakriti?host=/cloudsql/%s:%s:%s' "$DB_PASS" "$PROJECT_ID" "$REGION" "$DB_INSTANCE" | \
    gcloud secrets create db-url --data-file=-
fi
for s in whatsapp-token whatsapp-phone-id; do
  gcloud secrets describe "$s" >/dev/null 2>&1 || printf '' | gcloud secrets create "$s" --data-file=-
done

# Analytics + evals.
bq --location=asia-south1 mk -f --dataset "${PROJECT_ID}:vakriti" >/dev/null 2>&1 || true
bq mk -f --table "${PROJECT_ID}:vakriti.voice_eval" \
  id:STRING,lang:STRING,cond:STRING,heard:STRING,facts:STRING,first_audio_ms:INTEGER,extract_ms:INTEGER,tool_calls:INTEGER,n:INTEGER,correct:INTEGER,fallbacks:INTEGER,detail:STRING \
  >/dev/null 2>&1 || true

# Tracking loop: Pub/Sub topic (Scheduler job is created by deploy.sh once the service URL exists).
gcloud pubsub topics describe vakriti-track >/dev/null 2>&1 || gcloud pubsub topics create vakriti-track

gcloud auth application-default login --quiet || true
cat <<MSG
Bootstrap done.
  PROJECT_ID=$PROJECT_ID  REGION=$REGION  AI_REGION=$AI_REGION
  Bucket gs://$BUCKET (CMEK)   Cloud SQL $DB_INSTANCE   Secrets: db-url, whatsapp-*
Next: ./Backend/infra/deploy.sh
MSG
