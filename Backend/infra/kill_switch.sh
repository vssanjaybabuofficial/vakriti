#!/usr/bin/env bash
# Pause (or resume) live voice on vakriti-api without a full redeploy. Chat, drafts and tracking keep working.
#
#   PROJECT_ID=my-vakriti ./Backend/infra/kill_switch.sh on     # VAKRITI_KILL_SWITCH=true  (new revision)
#   PROJECT_ID=my-vakriti ./Backend/infra/kill_switch.sh off    # VAKRITI_KILL_SWITCH=false
#   PROJECT_ID=my-vakriti ./Backend/infra/kill_switch.sh status
#
# Use it when a budget alert arrives (50/150/250 USD e-mails). Add `stop` to also scale everything to zero
# instances right away (the services still answer, but nothing stays warm).
# Note: deploy.sh sets VAKRITI_KILL_SWITCH from $KILL_SWITCH (default false), so a redeploy turns it off again.
set -euo pipefail
: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-asia-south1}"
ACTION="${1:-status}"
command -v gcloud >/dev/null || { echo "gcloud is not installed" >&2; exit 1; }

case "$ACTION" in
  on|off)
    value=false; [ "$ACTION" = "on" ] && value=true
    gcloud run services update vakriti-api --project="$PROJECT_ID" --region="$REGION" \
      --update-env-vars="VAKRITI_KILL_SWITCH=${value}"
    echo "VAKRITI_KILL_SWITCH=${value} on vakriti-api"
    ;;
  stop)
    gcloud run services update vakriti-api --project="$PROJECT_ID" --region="$REGION" \
      --update-env-vars=VAKRITI_KILL_SWITCH=true --min-instances=0 --max-instances=1
    for svc in vakriti-worker demo-portal; do
      gcloud run services update "$svc" --project="$PROJECT_ID" --region="$REGION" --min-instances=0 --max-instances=1
    done
    for job in vakriti-track vakriti-retention vakriti-export vakriti-abuse-scan; do
      gcloud scheduler jobs pause "$job" --project="$PROJECT_ID" --location="$REGION" >/dev/null 2>&1 || true
    done
    echo "Live voice paused, every service at min 0 / max 1, scheduler jobs paused."
    echo "Resume: ./Backend/infra/kill_switch.sh off, then: gcloud scheduler jobs resume <job> --location=$REGION"
    ;;
  status)
    gcloud run services describe vakriti-api --project="$PROJECT_ID" --region="$REGION" \
      --format='value(spec.template.spec.containers[0].env)' | tr ';' '\n' | grep -i kill_switch || \
      echo "VAKRITI_KILL_SWITCH not set (off)"
    ;;
  *)
    echo "usage: $0 on|off|stop|status" >&2
    exit 2
    ;;
esac
