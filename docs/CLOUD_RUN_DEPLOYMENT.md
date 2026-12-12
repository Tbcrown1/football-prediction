# Cloud Run + Firestore deployment (not yet deployed)

This is the intended production runtime for autonomous ingestion and the public API. It requires a Google Cloud project with billing enabled, Firestore in Native mode, Artifact Registry, Cloud Run, Cloud Scheduler and service accounts. No football API key is required.

## 1. Configure the project

Set these values in your terminal:

```bash
PROJECT_ID="your-google-cloud-project-id"
REGION="europe-west1"
REPOSITORY="football-prediction"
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
  --set-env-vars "APP_ENV=production,FOOTBALL_STORAGE_BACKEND=firestore,GOOGLE_CLOUD_PROJECT=$PROJECT_ID,CORS_ORIGINS=https://your-frontend-domain.example" \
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
  --set-env-vars "APP_ENV=production,FOOTBALL_STORAGE_BACKEND=firestore,GOOGLE_CLOUD_PROJECT=$PROJECT_ID" \
  --task-timeout "60m" --max-retries 2
```

Test one manual execution first:

```bash
gcloud run jobs execute football-prediction-daily --region "$REGION" --wait
```

Then schedule it daily (example: 04:00 UTC):

```bash
gcloud scheduler jobs create http football-prediction-daily \
  --location "$REGION" --schedule "0 4 * * *" --time-zone "Etc/UTC" \
  --uri "https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/jobs/football-prediction-daily:run" \
  --http-method POST \
  --oauth-service-account "football-scheduler@$PROJECT_ID.iam.gserviceaccount.com"
```

Grant the Scheduler service account `roles/run.invoker` on the job. Verify the actual job URI and IAM bindings in the target project before enabling the schedule.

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
