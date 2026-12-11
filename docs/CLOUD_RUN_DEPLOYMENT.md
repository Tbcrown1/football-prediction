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
  --set-env-vars "APP_ENV=production,FOOTBALL_STORAGE_BACKEND=firestore,GOOGLE_CLOUD_PROJECT=$PROJECT_ID" \
  --allow-unauthenticated
```

Review CORS settings and API abuse controls before public launch. The API does not expose direct write operations to visitors.

## 5. Deploy the scheduled ingestion/evaluation job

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

## 6. Operational checks before public release

- Confirm Firestore database region, backup/export plan and retention.
- Verify Cloud Run service account permissions and Scheduler invocation.
- Confirm source freshness and competition coverage in `/api/v1/system/data-health`.
- Confirm the latest backtest and promotion decision in `/api/v1/system/model-status`.
- Add alerting for failed source fetches, zero new fixtures, stale data and failed scheduled runs.
- Keep public forecast publishing disabled until model validation and immutable forecast/result storage are complete.

This guide is a deployment recipe only. It does not mean any Google Cloud resources have been created or deployed.

## Firestore access boundary

The API and scheduled job use the server-side Firestore client with the attached Cloud Run service identity. Server SDK calls are authorized by Google Cloud IAM and bypass Firestore Security Rules. Keep the Firestore rules restrictive for browser clients; never embed server credentials in the React app. Visitors should read public forecast information through the read-only API only.
