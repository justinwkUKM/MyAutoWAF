#!/usr/bin/env bash
# Run after the one-time Cloud SQL, Artifact Registry and IAM setup in Lesson 9.
set -euo pipefail
cd "$(dirname "$0")"
: "${PROJECT_ID:?Choose a dedicated lab project in Lesson 9}"
: "${REGION:?Choose a region in Lesson 9}"
: "${SQL_INSTANCE:?Supply the name of your lab Cloud SQL instance}"
mode=${1:-alert}
case "$mode" in
  alert|enforce) ;;
  *) echo "Usage: bash deploy-cloud.sh [alert|enforce]" >&2; exit 2 ;;
esac

cloud() { gcloud --project="$PROJECT_ID" "$@"; }
account=$(cloud auth list --filter=status:ACTIVE --format='value(account)')
if [[ -z "$account" ]]; then
  echo "Sign in first with gcloud auth login." >&2
  exit 1
fi
connection=$(cloud sql instances describe "$SQL_INSTANCE" --format='value(connectionName)')
if [[ "$connection" != "$PROJECT_ID:$REGION:$SQL_INSTANCE" ]]; then
  echo "Check the instance name, project and region." >&2
  exit 1
fi

identity="myautowaf-run@$PROJECT_ID.iam.gserviceaccount.com"
image="$REGION-docker.pkg.dev/$PROJECT_ID/myautowaf/lab:$(date -u +%Y%m%d%H%M%S)"
printf 'Account %s\nProject %s\nRegion %s\nCloud SQL %s\nMode %s\n' \
  "$account" "$PROJECT_ID" "$REGION" "$SQL_INSTANCE" "$mode"
read -r -p 'Build and deploy the billable myautowaf-lab service? Type deploy to proceed: ' choice
[[ "$choice" == deploy ]] || exit 1

# Only files on the .gcloudignore allowlist are sent to Cloud Build.
cloud builds submit . --region="$REGION" --tag="$image" --ignore-file=.gcloudignore
cloud run deploy myautowaf-lab --region="$REGION" --execution-environment=gen2 \
  --service-account="$identity" --set-cloudsql-instances="$connection" \
  --no-allow-unauthenticated --invoker-iam-check --min=0 --max=2 --concurrency=8 \
  --container=waf --image="$image" --port=8080 --depends-on=origin \
  --args=waf_proxy:app,--port,8080 \
  --set-env-vars="ORIGIN_URL=http://127.0.0.1:8001,WAF_MODE=$mode,WAF_LAYERS=both,PGHOST=/cloudsql/$connection,PGDATABASE=demo,PGUSER=lab" \
  --set-secrets=PGPASSWORD=myautowaf-db:1 \
  --container=origin --image="$image" --args=demo_site:app,--port,8001 \
  --startup-probe=httpGet.path=/,httpGet.port=8001,periodSeconds=2,timeoutSeconds=1,failureThreshold=15
