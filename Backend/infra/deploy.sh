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
cd "$(dirname "$0")/.."

gcloud builds submit --config Backend/infra/cloudbuild.yaml --substitutions="_REPO=${REPO},_TAG=${TAG}" .

gcloud run deploy vakriti-portal-mock --image="${REPO}/portal-mock:${TAG}" --region="$REGION" \
  --allow-unauthenticated --max-instances=1 --memory=512Mi
PORTAL_URL="$(gcloud run services describe vakriti-portal-mock --region="$REGION" --format='value(status.url)')"

# Single instance: the prototype keeps live sessions, HITL futures and the undo timers in memory.
# (Scale-out path: move EventBus/HITL to Pub/Sub + Memorystore and pin sessions with affinity.)
gcloud run deploy vakriti --image="${REPO}/backend:${TAG}" --region="$REGION" --service-account="$SA" \
  --allow-unauthenticated --min-instances=1 --max-instances=1 --cpu=2 --memory=2Gi --timeout=3600 \
  --session-affinity --no-cpu-throttling \
  --add-cloudsql-instances="${PROJECT_ID}:${REGION}:${DB_INSTANCE}" \
  --set-env-vars="VAKRITI_USE_VERTEX=true,VAKRITI_GCP_PROJECT=${PROJECT_ID},VAKRITI_GCP_LOCATION=${AI_REGION},VAKRITI_DOC_VAULT_BUCKET=${BUCKET},VAKRITI_PORTAL_BASE_URL=${PORTAL_URL}" \
  --set-secrets="VAKRITI_DATABASE_URL=db-url:latest,VAKRITI_WHATSAPP_TOKEN=whatsapp-token:latest,VAKRITI_WHATSAPP_PHONE_ID=whatsapp-phone-id:latest"
URL="$(gcloud run services describe vakriti --region="$REGION" --format='value(status.url)')"

# Tracking loop: Scheduler (daily) -> Pub/Sub -> push to /tasks/track (cases are only polled when due, 5-7 days).
gcloud pubsub subscriptions describe vakriti-track-push >/dev/null 2>&1 || \
  gcloud pubsub subscriptions create vakriti-track-push --topic=vakriti-track \
    --push-endpoint="${URL}/tasks/track" --push-auth-service-account="$SA" --ack-deadline=600
gcloud scheduler jobs describe vakriti-track-daily --location="$REGION" >/dev/null 2>&1 || \
  gcloud scheduler jobs create pubsub vakriti-track-daily --location="$REGION" --schedule="0 9 * * *" \
    --time-zone="Asia/Kolkata" --topic=vakriti-track --message-body='{"run":"due"}'

echo "Console: ${URL}"
echo "Portal (mock): ${PORTAL_URL}"
