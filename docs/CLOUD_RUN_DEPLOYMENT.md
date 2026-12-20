# Cloud Run + Firestore deployment (not yet deployed)

This is the intended production runtime for autonomous ingestion and the public API. It requires a Google Cloud project with billing enabled, Firestore in Native mode, Artifact Registry, Cloud Run, Cloud Scheduler and service accounts. No football API key is required.

## 1. Configure the project

Set these values in your terminal:

```bash
PROJECT_ID="your-google-cloud-project-id"
REGION="europe-west1"
REPOSITORY="football-prediction"
FIRESTORE_DATABASE_ID="(default)"
```

Enable required services:

```bash
gcloud services enable run.googleapis.com \
  cloudscheduler.googleapis.com artifactregistry.googleapis.com \
  cloudbuild.googleapis.com firestore.googleapis.com
```

Create a Firestore database in Native mode in the selected region before running the jobs.

## 2. Build and publish the API image

From the repository root:

```bash
gcloud artifacts repositories create "$REPOSITORY" \
  --repository-format=docker --location="$REGION"

gcloud builds submit services/api \
  --tag "$REGION-docker.pkg.dev/$PROJECT_ID/$REPOSITORY/api:latest"
```

## 3. Create service identities and permissions

Create a dedicated Cloud Run runtime service account. Grant it only the Firestore permissions needed to read/write the application's collections (for initial setup, the predefined Cloud Datastore User role can be used; tighten it with a custom role after validating the required permissions).

Create a separate Cloud Scheduler service account and grant it permission to execute the Cloud Run Job. Do not create or commit service-account JSON keys. Use attached service identities and Application Default Credentials.

## 4. Deploy the public API

```bash
gcloud run deploy football-prediction-api \
  --image "$REGION-docker.pkg.dev/$PROJECT_ID/$REPOSITORY/api:latest" \
  --region "$REGION" --service-account "football-runtime@$PROJECT_ID.iam.gserviceaccount.com" \
  --ingress internal-and-cloud-load-balancing \
  --max-instances 5 --concurrency 40 --memory 512Mi --cpu 1 --timeout 30s \
  --set-env-vars "APP_ENV=production,FOOTBALL_STORAGE_BACKEND=firestore,GOOGLE_CLOUD_PROJECT=$PROJECT_ID,FIRESTORE_DATABASE_ID=$FIRESTORE_DATABASE_ID,CORS_ORIGINS=https://your-frontend-domain.example" \
  --allow-unauthenticated
```

Before this service is exposed publicly, provision a global external Application Load Balancer with a serverless NEG and attach a Cloud Armor security policy with rate-based throttling/ban rules. The `internal-and-cloud-load-balancing` ingress setting prevents visitors from bypassing that edge policy through the direct Cloud Run URL. `--allow-unauthenticated` is intentional only for the read-only public GET API; there are no public write routes. Set the exact frontend HTTPS origin in `CORS_ORIGINS`. Production `/docs`, `/redoc` and `/openapi.json` routes are disabled, and security response headers are added by the API.


## 5. Deploy the public frontend

The React/Vite app is a static site. Netlify is one suitable host; any static host that supports build-time environment variables can be used.

For Netlify, configure:
- Base directory: `apps/web`
- Build command: `npm ci && npm run build`
- Publish directory: `apps/web/dist` (or `dist` if the host resolves paths relative to the base directory)
- Required build environment variable: `VITE_API_BASE_URL=https://YOUR-PUBLIC-API-LOAD-BALANCER-URL`

The API base URL is public configuration, not a secret. The production build fails if `VITE_API_BASE_URL` is missing, preventing a broken bundle that silently calls localhost. Never place Google service-account credentials or private keys in Vite environment variables.

After the frontend receives its final domain, update the Cloud Run API's `CORS_ORIGINS` to that exact HTTPS origin and redeploy the API. Do not use the example domain literally. Test the website against the deployed API and verify browser requests succeed without CORS errors.

## 6. Deploy the scheduled ingestion/evaluation job

```bash
gcloud run jobs create football-prediction-daily \
  --image "$REGION-docker.pkg.dev/$PROJECT_ID/$REPOSITORY/api:latest" \
  --region "$REGION" \
  --service-account "football-runtime@$PROJECT_ID.iam.gserviceaccount.com" \
  --command "python" --args "-m,app.jobs.run_daily" \
  --set-env-vars "APP_ENV=production,FOOTBALL_STORAGE_BACKEND=firestore,GOOGLE_CLOUD_PROJECT=$PROJECT_ID,FIRESTORE_DATABASE_ID=$FIRESTORE_DATABASE_ID" \
  --task-timeout "60m" --max-retries 2
```

Test one manual execution first:

```bash
gcloud run jobs execute football-prediction-daily --region "$REGION" --wait
```

Then schedule the existing daily pipeline every three hours (Nigeria time):

```bash
gcloud scheduler jobs create http football-prediction-daily \
  --location "$REGION" --schedule "0 */3 * * *" --time-zone "Africa/Lagos" \
  --uri "https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/jobs/football-prediction-daily:run" \
  --http-method POST \
  --oauth-service-account "football-scheduler@$PROJECT_ID.iam.gserviceaccount.com"
```

Grant the Scheduler service account `roles/run.invoker` on the job. If the Scheduler job already exists, update it rather than creating a duplicate:\n\n```bash\ngcloud scheduler jobs update http football-prediction-daily \\\n  --location "$REGION" --schedule "0 */3 * * *" --time-zone "Africa/Lagos"\n```\n\nVerify the actual job URI and IAM bindings in the target project before enabling the schedule. The job refreshes factual data, reevaluates models, creates immutable candidate snapshots and invokes the existing governed publication stage. Repeated runs are idempotent for an unchanged fixture/model/date snapshot; previously published records are never overwritten.

## 7. Operational checks before public release

- Confirm Firestore database region, backup/export plan and retention.
- Verify the external load balancer, Cloud Armor rate policy and Cloud Run ingress restriction before allowing public traffic.
- Verify API docs/schema routes are disabled in production, security headers are present, and CORS permits only the exact frontend origin.
- Confirm the Cloud Run service runs as a non-root container user and has a maximum-instance/resource budget.
- Verify Cloud Run service account permissions and Scheduler invocation.
- Confirm source freshness and competition coverage in `/api/v1/system/data-health`.
- Confirm the latest backtest and promotion decision in `/api/v1/system/model-status`.
- Add alerting for failed source fetches, zero new fixtures, stale data and failed scheduled runs.
- Keep public forecast publishing disabled until model validation and immutable forecast/result storage are complete.

This guide is a deployment recipe only. It does not mean any Google Cloud resources have been created or deployed.

## Firestore access boundary

The API and scheduled job use the server-side Firestore client with the attached Cloud Run service identity. Server SDK calls are authorized by Google Cloud IAM and bypass Firestore Security Rules. Keep the Firestore rules restrictive for browser clients; never embed server credentials in the React app. Visitors should read public forecast information through the read-only API only.


## 8. Edge rate limiting with Cloud Armor

Cloud Run is configured with `--ingress internal-and-cloud-load-balancing` so requests must arrive through the external Application Load Balancer. Create a Cloud Armor policy and attach it to the backend service that points to the serverless NEG:

```bash
gcloud compute security-policies create football-api-policy

gcloud compute security-policies rules create 1000 \
  --security-policy=football-api-policy \
  --expression="true" \
  --action=throttle \
  --rate-limit-threshold-count=120 \
  --rate-limit-threshold-interval-sec=60 \
  --conform-action=allow \
  --exceed-action=deny-429 \
  --enforce-on-key=IP \
  --preview

gcloud compute backend-services update football-api-backend \
  --global --security-policy=football-api-policy
```

The 120-requests-per-minute threshold is a provisional starting point, not a contractual quota. The rule is initially created in preview mode. Review Cloud Armor request logs against normal traffic, then enforce it only after tuning:

```bash
gcloud compute security-policies rules update 1000 \
  --security-policy=football-api-policy \
  --no-preview
```

Replace `football-api-backend` with the actual backend service created for the serverless NEG. Cloud Armor supports both throttling and rate-based bans; start with throttling to reduce the risk of blocking legitimate visitors. Rate thresholds are approximate abuse controls, not strict licensing quotas.

Do not expose the default Cloud Run URL around the load balancer. The Cloud Run ingress restriction is required because direct access to a serverless service URL can otherwise bypass the Cloud Armor policy.

## 9. Health checks, monitoring and alerts

The API exposes two separate checks:

- `/health`: process liveness; it does not depend on the database.
- `/ready`: checks that the configured SQLite or Firestore backend accepts a lightweight read. It returns HTTP 503 when storage is unavailable.

After deployment, verify both endpoints through the public load-balancer URL:

```bash
curl -i "https://YOUR-PUBLIC-API-URL/health"
curl -i "https://YOUR-PUBLIC-API-URL/ready"
```

Create Cloud Monitoring uptime checks for both endpoints. Configure alerts for:
- API 5xx rate and elevated latency.
- Failed Cloud Run Job executions and missed/failed Scheduler invocations.
- Repeated source-fetch failures, zero newly ingested fixtures and stale source snapshots.
- Forecast generation or performance-snapshot failures.

Review Cloud Logging and Cloud Armor request logs during staging. A successful liveness check alone does not prove Firestore access; use `/ready` as the storage-read check.

## 10. Firestore backups and recovery drills

Use a daily managed backup schedule and enable point-in-time recovery (PITR) where the project budget permits:

```bash
gcloud firestore backups schedules create \
  --database="$FIRESTORE_DATABASE_ID" \
  --recurrence=daily \
  --retention=14w

gcloud firestore databases update \
  --database="$FIRESTORE_DATABASE_ID" \
  --enable-pitr

gcloud firestore backups schedules list \
  --database="$FIRESTORE_DATABASE_ID"
```

Firestore scheduled backups support up to 14 weeks of retention; PITR retains a seven-day recovery window. Both have storage/operation costs. Confirm billing and the required backup-schedule/PITR IAM permissions before enabling them.

A restore operation creates a **new database**. Never overwrite the live database as the first recovery test. List backups and restore one to a separate database ID:

```bash
gcloud firestore backups list --location="$REGION"

BACKUP_ID="replace-with-a-listed-backup-id"
gcloud firestore databases restore \
  --source-backup="projects/$PROJECT_ID/locations/$REGION/backups/$BACKUP_ID" \
  --destination-database="football-restore-test"
```

Then deploy a temporary API/job configuration with `FIRESTORE_DATABASE_ID=football-restore-test` and verify `/ready`, archived forecasts, source observations, model evaluations and the materialized performance report. Reapply and verify Firestore Security Rules and IAM on the restored database. Only after a documented restore drill should the backup plan be considered verified.

The application reads `FIRESTORE_DATABASE_ID` so a staging or recovery deployment can target a non-default Firestore database without changing code. The normal production database ID remains `(default)` unless explicitly configured otherwise.
