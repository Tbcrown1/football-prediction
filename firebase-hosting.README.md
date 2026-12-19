# Firebase Hosting deployment

Firebase Hosting serves the static React website. The FastAPI service remains on Cloud Run in `africa-south1`; the website calls that API directly over HTTPS.

## Important production security design

- The Cloud Run API must be deployed with `APP_ENV=production` before it is made public.
- In production, the API middleware allows only `GET` and `HEAD` requests to `/health`, `/api/v1/forecasts/today`, and `/api/v1/public/status`.
- All other paths return 404. The detailed `/api/v1/system/*` routes, readiness endpoint and API schema are not public.
- The public status endpoint returns aggregate source counts, limited model-governance status, today's publication count/date/model and settled-forecast performance fields. It does not return source URLs, raw match data, or full governance reports.
- Keep Firestore server-managed. Do not add public Firestore reads or client credentials.
- Forecast publication is a separate governed stage. It publishes at most ten fixtures per forecast date, and only when model governance, evaluation recency, source freshness, future-date, probability and fixture-integrity checks pass. Fewer than ten may be published when fewer than ten fixtures qualify.

Firebase Hosting's native Cloud Run rewrites do not support the API's existing `africa-south1` region. Do not add a rewrite to `firebase.json` for this service. Use the API's HTTPS URL as the frontend build-time `VITE_API_BASE_URL` and configure exact production CORS origins on Cloud Run.

## Project

Google Cloud / Firebase project: `football-prediction-2026`

Cloud Run API service: `football-prediction-api`

Region: `africa-south1`

API URL: `https://football-prediction-api-70537028722.africa-south1.run.app`

Firebase Hosting output: `apps/web/dist`

## Deployment order

Only deploy after the production API code containing the route allowlist has been merged and deployed. Do not make the current private service public before that protection is active.

### 1. Build and deploy the protected API revision

Run these commands from the repository's `services/api` folder after the code has been merged:

```powershell
$IMAGE = "africa-south1-docker.pkg.dev/football-prediction-2026/football-prediction/api:production"
gcloud.cmd builds submit --project football-prediction-2026 --tag $IMAGE .
gcloud.cmd run services update football-prediction-api `
  --project football-prediction-2026 `
  --region africa-south1 `
  --image $IMAGE `
  --update-env-vars "APP_ENV=production,CORS_ORIGINS=https://football-prediction-2026.web.app"
```

This updates the existing Cloud Run service and creates a new revision; it does not grant public access. Keep the service private while you test the new revision with an authenticated identity token. Do not run these commands from the repository root; the Dockerfile is inside `services/api`. Confirm `/health` and `/api/v1/public/status` return successfully, while `/ready`, `/docs`, `/api/v1/system/data-quality` return 404 and write methods return 405.

Only after those checks pass, grant public invocation:

```powershell
gcloud.cmd run services add-iam-policy-binding football-prediction-api `
  --project football-prediction-2026 `
  --region africa-south1 `
  --member="allUsers" `
  --role="roles/run.invoker"
```

Add any verified custom domain to `CORS_ORIGINS` before using it. Do not include wildcard origins. The `firebaseapp.com` alias is not enabled unless you add it explicitly.

### 2. Build the website

From the repository root:

```powershell
cd apps/web
npm.cmd ci
$env:VITE_API_BASE_URL = "https://football-prediction-api-70537028722.africa-south1.run.app"
npm.cmd run build
cd ../..
```

The Vite production config intentionally requires `VITE_API_BASE_URL`. It is a public API base URL, not a secret. Never place service-account credentials or private keys in `VITE_*` variables.

### 3. Confirm Firebase project and deploy Hosting

Authenticate with Firebase CLI and confirm the selected project before deployment:

```powershell
firebase.cmd projects:list
firebase.cmd hosting:sites:list --project football-prediction-2026
firebase.cmd deploy --only hosting --project football-prediction-2026
```

This deploys Hosting only. Firestore rules are not changed by this command. Deploy rules separately only after reviewing the target database and security rules.

### 4. Verify the live site

- Open `https://football-prediction-2026.web.app`.
- Confirm the site loads on desktop and mobile.
- Confirm the browser Network panel shows API calls to the configured Cloud Run URL and no CORS errors.
- Confirm the API returns only forecasts that passed the governed publication checks; if none qualify, the site must show the empty state.
- Confirm internal system routes remain blocked from the public internet.

Do not deploy Firestore rules or enable forecast publishing as part of the static website deployment.
