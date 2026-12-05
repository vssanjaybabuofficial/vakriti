#!/usr/bin/env bash
# Build and deploy Vakriti to Cloud Run (portal-mock + voice gateway/console) and wire the tracking scheduler.
set -euo pipefail
: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-asia-south1}"
AI_REGION="${AI_REGION:-us-central1}"
DB_INSTANCE="${DB_INSTANCE:-vakriti-db}"
BUCKET="${BUCKET:-${PROJECT_ID}-doc-vault}"
SA="vakriti-run@${PROJECT_ID}.iam.gserviceaccount.com"
REPO="${REGION}-docker.pkg.dev/${PROJECT_ID}/vakriti"
TAG="$(date +%Y%m%d-%H%M%S)"
cd "$(dirname "$0")/../.."   # repo root: Docker build context

gcloud builds submit --config Backend/infra/cloudbuild.yaml --substitutions="_REPO=${REPO},_TAG=${TAG}" .

gcloud run deploy vakriti-portal-mock --image="${REPO}/portal-mock:${TAG}" --region="$REGION" \
  --allow-unauthenticated --max-instances=1 --memory=512Mi
PORTAL_URL="$(gcloud run services describe vakriti-portal-mock --region="$REGION" --format='value(status.url)')"

# Agent memory on Google Cloud: Firestore + Vector Search (from bootstrap.sh) and Memory Bank on the Agent Engine
# instance (from agent_engine_deploy.py; until it exists, lessons are not stored and recall uses facts only).
VECTOR_REGION="${VECTOR_REGION:-$REGION}"
VECTOR_INDEX="$(gcloud ai indexes list --region="$VECTOR_REGION" --filter="displayName=vakriti-semantic" --format='value(name)')"
VECTOR_ENDPOINT="$(gcloud ai index-endpoints list --region="$VECTOR_REGION" --filter="displayName=vakriti-semantic-endpoint" --format='value(name)')"
AGENT_ENGINE="${AGENT_ENGINE:-$(curl -fsS -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  "https://${AI_REGION}-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/locations/${AI_REGION}/reasoningEngines" 2>/dev/null | \
  python3 -c 'import json,sys; print(next((e["name"] for e in json.load(sys.stdin).get("reasoningEngines", []) if e.get("displayName") == "Vakriti Case Supervisor"), ""))' 2>/dev/null || true)}"
MEMORY_ENV="VAKRITI_MEMORY_BACKEND=gcp,VAKRITI_VECTOR_LOCATION=${VECTOR_REGION},VAKRITI_VECTOR_INDEX=${VECTOR_INDEX},VAKRITI_VECTOR_ENDPOINT=${VECTOR_ENDPOINT},VAKRITI_AGENT_ENGINE=${AGENT_ENGINE}"

# Single instance: the prototype keeps live sessions, HITL futures and the undo timers in memory.
# (Scale-out path: move EventBus/HITL to Pub/Sub + Memorystore and pin sessions with affinity.)
gcloud run deploy vakriti --image="${REPO}/backend:${TAG}" --region="$REGION" --service-account="$SA" \
  --allow-unauthenticated --min-instances=1 --max-instances=1 --cpu=2 --memory=2Gi --timeout=3600 \
  --session-affinity --no-cpu-throttling \
  --add-cloudsql-instances="${PROJECT_ID}:${REGION}:${DB_INSTANCE}" \
  --set-env-vars="VAKRITI_USE_VERTEX=true,VAKRITI_GCP_PROJECT=${PROJECT_ID},VAKRITI_GCP_LOCATION=${AI_REGION},VAKRITI_DOC_VAULT_BUCKET=${BUCKET},VAKRITI_PORTAL_BASE_URL=${PORTAL_URL},VAKRITI_ANALYTICS_DATASET=vakriti,${MEMORY_ENV}" \
  --set-secrets="VAKRITI_DATABASE_URL=db-url:latest,VAKRITI_WHATSAPP_TOKEN=whatsapp-token:latest,VAKRITI_WHATSAPP_PHONE_ID=whatsapp-phone-id:latest"
URL="$(gcloud run services describe vakriti --region="$REGION" --format='value(status.url)')"

# Tracking loop: Scheduler (daily) -> Pub/Sub -> push to /tasks/track (cases are only polled when due, 5-7 days).
gcloud pubsub subscriptions describe vakriti-track-push >/dev/null 2>&1 || \
  gcloud pubsub subscriptions create vakriti-track-push --topic=vakriti-track \
    --push-endpoint="${URL}/tasks/track" --push-auth-service-account="$SA" --ack-deadline=600
gcloud scheduler jobs describe vakriti-track-daily --location="$REGION" >/dev/null 2>&1 || \
  gcloud scheduler jobs create pubsub vakriti-track-daily --location="$REGION" --schedule="0 9 * * *" \
    --time-zone="Asia/Kolkata" --topic=vakriti-track --message-body='{"run":"due"}'

# Analytics: Scheduler (hourly) -> Pub/Sub -> push to /tasks/export (audit + episodic rows -> BigQuery dataset vakriti).
gcloud pubsub subscriptions describe vakriti-export-push >/dev/null 2>&1 || \
  gcloud pubsub subscriptions create vakriti-export-push --topic=vakriti-export \
    --push-endpoint="${URL}/tasks/export" --push-auth-service-account="$SA" --ack-deadline=600
gcloud scheduler jobs describe vakriti-export-hourly --location="$REGION" >/dev/null 2>&1 || \
  gcloud scheduler jobs create pubsub vakriti-export-hourly --location="$REGION" --schedule="0 * * * *" \
    --time-zone="Asia/Kolkata" --topic=vakriti-export --message-body='{"run":"export"}'

echo "Console: ${URL}"
echo "Portal (mock): ${PORTAL_URL}"
