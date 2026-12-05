#!/usr/bin/env bash
# One-time Google Cloud setup for the Vakriti prototype. Idempotent where possible.
# Prereqs: gcloud installed (brew install --cask google-cloud-sdk), coupon redeemed on a billing account.
# Usage: PROJECT_ID=vakriti-proto BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX ./Backend/infra/bootstrap.sh
set -euo pipefail
: "${PROJECT_ID:?set PROJECT_ID}"
# BILLING_ACCOUNT is only needed if the project is not yet linked to billing (it also enables the budget alert).
BILLING_ACCOUNT="${BILLING_ACCOUNT:-}"
REGION="${REGION:-asia-south1}"          # Mumbai: data residency + lowest latency to TN users
AI_REGION="${AI_REGION:-us-central1}"    # Vertex AI Live / native-audio availability
DB_INSTANCE="${DB_INSTANCE:-vakriti-db}"
BUCKET="${BUCKET:-${PROJECT_ID}-doc-vault}"
SA="vakriti-run@${PROJECT_ID}.iam.gserviceaccount.com"

# New service accounts / service agents take a while to propagate in IAM: retry until they are visible.
retry() { for attempt in 1 2 3 4 5 6 7 8 9 10; do "$@" && return 0; echo "  retrying in 15s ($attempt/10)..."; sleep 15; done; return 1; }

gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1 || gcloud projects create "$PROJECT_ID" --name="Vakriti"
gcloud config set project "$PROJECT_ID"
if [ "$(gcloud billing projects describe "$PROJECT_ID" --format='value(billingEnabled)')" != "True" ]; then
  : "${BILLING_ACCOUNT:?project has no billing: set BILLING_ACCOUNT (gcloud billing accounts list)}"
  gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT"
fi

gcloud services enable \
  aiplatform.googleapis.com run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  sqladmin.googleapis.com storage.googleapis.com cloudkms.googleapis.com dlp.googleapis.com \
  secretmanager.googleapis.com pubsub.googleapis.com cloudscheduler.googleapis.com cloudtrace.googleapis.com \
  logging.googleapis.com bigquery.googleapis.com discoveryengine.googleapis.com billingbudgets.googleapis.com \
  firestore.googleapis.com

# Budget alerts at 50/80/100% so the hackathon credits are never exceeded silently.
[ -n "$BILLING_ACCOUNT" ] && gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" --display-name="vakriti-credits" \
  --budget-amount="${BUDGET_INR:-25000}INR" --filter-projects="projects/${PROJECT_ID}" \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.8 --threshold-rule=percent=1.0 || true

# Service account for Cloud Run (least privilege).
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create vakriti-run --display-name="Vakriti Cloud Run"
for role in roles/aiplatform.user roles/cloudsql.client roles/storage.objectAdmin roles/secretmanager.secretAccessor \
            roles/cloudtrace.agent roles/logging.logWriter roles/dlp.user roles/bigquery.dataEditor roles/bigquery.jobUser roles/pubsub.subscriber roles/datastore.user; do
  retry gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$SA" --role="$role" --condition=None -q >/dev/null
done

gcloud artifacts repositories describe vakriti --location="$REGION" >/dev/null 2>&1 || \
  gcloud artifacts repositories create vakriti --repository-format=docker --location="$REGION"

# KMS key (CMEK) for the document vault.
gcloud kms keyrings describe vakriti --location="$REGION" >/dev/null 2>&1 || gcloud kms keyrings create vakriti --location="$REGION"
gcloud kms keys describe doc-vault --keyring=vakriti --location="$REGION" >/dev/null 2>&1 || \
  gcloud kms keys create doc-vault --keyring=vakriti --location="$REGION" --purpose=encryption --rotation-period=90d \
    --next-rotation-time="$(date -u -v+90d +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d '+90 days' +%Y-%m-%dT%H:%M:%SZ)"
GCS_SA="$(gcloud storage service-agent --project="$PROJECT_ID")"
retry gcloud kms keys add-iam-policy-binding doc-vault --keyring=vakriti --location="$REGION" \
  --member="serviceAccount:${GCS_SA}" --role=roles/cloudkms.cryptoKeyEncrypterDecrypter -q >/dev/null
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access \
    --default-encryption-key="projects/${PROJECT_ID}/locations/${REGION}/keyRings/vakriti/cryptoKeys/doc-vault"

# Cloud SQL Postgres (smallest tier for the prototype): cases and the hash-chained audit log.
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

# Agent memory (app/memory/gcp.py): Firestore holds episodic + procedural memory and the semantic fact documents.
gcloud firestore databases describe --database="(default)" >/dev/null 2>&1 || \
  gcloud firestore databases create --database="(default)" --location="$REGION" --type=firestore-native
# Composite indexes for episodic recall (equality filters + newest first). Re-running prints "already exists".
for fields in "case_id" "agent" "agent action" "case_id agent"; do
  args=(); for f in $fields; do args+=(--field-config="field-path=$f,order=ascending"); done
  gcloud firestore indexes composite create --database="(default)" --collection-group=memory_episodic \
    "${args[@]}" --field-config=field-path=ts,order=descending --async >/dev/null 2>&1 || true
done

# Semantic vectors: Vertex AI Vector Search, streaming updates, 768-d gemini-embedding-001 vectors, unit-normalised
# so DOT_PRODUCT equals cosine similarity. The deployed endpoint runs continuously (e2-standard-2, ~US$70/month).
VECTOR_REGION="${VECTOR_REGION:-$REGION}"
INDEX="$(gcloud ai indexes list --region="$VECTOR_REGION" --filter="displayName=vakriti-semantic" --format='value(name)' 2>/dev/null)"
if [ -z "$INDEX" ]; then
  META="$(mktemp)"
  cat > "$META" <<'JSON'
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
  echo "Deploying the vector index (takes 20-40 minutes; the app uses keyword recall until it is ready)..."
  gcloud ai index-endpoints deploy-index "$ENDPOINT" --region="$VECTOR_REGION" --index="$INDEX" \
    --deployed-index-id=vakriti_semantic --display-name=vakriti-semantic \
    --machine-type=e2-standard-2 --min-replica-count=1 --max-replica-count=1 || true
fi

# Analytics + evals.
bq --location=asia-south1 mk -f --dataset "${PROJECT_ID}:vakriti" >/dev/null 2>&1 || true
bq mk -f --table "${PROJECT_ID}:vakriti.voice_eval" \
  id:STRING,lang:STRING,cond:STRING,heard:STRING,facts:STRING,first_audio_ms:INTEGER,extract_ms:INTEGER,tool_calls:INTEGER,n:INTEGER,correct:INTEGER,fallbacks:INTEGER,detail:STRING \
  >/dev/null 2>&1 || true

# Tracking loop: Pub/Sub topic (Scheduler job is created by deploy.sh once the service URL exists).
gcloud pubsub topics describe vakriti-track >/dev/null 2>&1 || gcloud pubsub topics create vakriti-track
# Analytics export topic (audit + episodic memory -> BigQuery; the app creates the tables on first run).
gcloud pubsub topics describe vakriti-export >/dev/null 2>&1 || gcloud pubsub topics create vakriti-export

[ -t 0 ] && { gcloud auth application-default print-access-token >/dev/null 2>&1 || gcloud auth application-default login --quiet || true; }
cat <<MSG
Bootstrap done.
  PROJECT_ID=$PROJECT_ID  REGION=$REGION  AI_REGION=$AI_REGION
  Bucket gs://$BUCKET (CMEK)   Cloud SQL $DB_INSTANCE   Secrets: db-url, whatsapp-*
  Firestore (default) in $REGION   Vector Search index vakriti-semantic (endpoint vakriti-semantic-endpoint)
Next: ./Backend/infra/deploy.sh
MSG
