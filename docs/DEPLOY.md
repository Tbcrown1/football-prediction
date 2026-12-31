# Deploying (current production setup)

Project `football-prediction-2026`, region `africa-south1`.

| Part | Runs as |
|---|---|
| Website | Firebase Hosting (`apps/web/dist`) |
| API | Cloud Run service `football-prediction-api` |
| Daily pipeline | Cloud Run Job running `python -m app.jobs.run_daily` |
| Database | Firestore |

Merging to `main` does not deploy anything by itself.

## 1. Results feed (needed for publication)

The engine withholds a league when the results of its recent fixtures are missing. The OpenFootball
files are community-maintained and can fall weeks behind, so set a free
[football-data.org](https://www.football-data.org/client/register) token on the job. It covers the
eight European leagues. It does not cover the Nigeria Professional Football League.
Check that their terms allow your use, especially if the site earns money.

```bash
gcloud config set project football-prediction-2026
gcloud services enable secretmanager.googleapis.com
printf '%s' 'PASTE_TOKEN_HERE' | gcloud secrets create football-data-token --data-file=-
gcloud run jobs list --region africa-south1          # note the job name
gcloud run jobs describe JOB_NAME --region africa-south1 \
  --format='value(spec.template.spec.template.spec.serviceAccountName)'
gcloud secrets add-iam-policy-binding football-data-token \
  --member='serviceAccount:SERVICE_ACCOUNT' --role='roles/secretmanager.secretAccessor'
```

## 2. API and job

From the repository root:

```bash
IMAGE=africa-south1-docker.pkg.dev/football-prediction-2026/football-prediction/api:$(git rev-parse --short HEAD)
gcloud builds submit services/api --tag "$IMAGE"
gcloud run services update football-prediction-api --region africa-south1 --image "$IMAGE"
gcloud run jobs update JOB_NAME --region africa-south1 --image "$IMAGE" \
  --task-timeout 30m \
  --update-secrets FOOTBALL_DATA_ORG_TOKEN=football-data-token:latest
gcloud run jobs execute JOB_NAME --region africa-south1 --wait
```

In the job log, check that `competitions_withheld_for_missing_results` is what you expect and that
`published_count` is above zero when fixtures fall within the next two days.

## 3. Website

```bash
cd apps/web
npm ci
VITE_API_BASE_URL=https://football-prediction-api-70537028722.africa-south1.run.app npm run build
cd ../..
firebase deploy --only hosting --project football-prediction-2026
```

The API's `CORS_ORIGINS` must contain `https://football-prediction-2026.web.app`.

## Settings (job environment variables)

| Name | Default | Meaning |
|---|---|---|
| `FOOTBALL_DATA_ORG_TOKEN` | unset | Enables the results feed |
| `PUBLISH_HORIZON_DAYS` | 2 | How far ahead fixtures are published |
| `MIN_PICK_CONFIDENCE` | 0.5 | Lowest probability that can be published |
| `MAX_RESULT_LAG_DAYS` | 10 | Age a fixture may reach without a result before it counts as missing |

At most ten forecasts are published per match date. Published forecasts are never replaced.

## Rolling back

Cloud Run keeps old revisions:
`gcloud run services update-traffic football-prediction-api --region africa-south1 --to-revisions REVISION=100`.
Point the job back at the previous image with `gcloud run jobs update`.
In Firebase Hosting, use "Rollback" in the console's release history.

## Cost

Match history is stored as one compressed Firestore document per source and only rewritten when it
changes. The API caches public reads for five minutes. Set a budget alert in Google Cloud Billing;
the Blaze plan has no automatic spending cap.
