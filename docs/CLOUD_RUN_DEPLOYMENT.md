# Production deployment and operations runbook

Last verified: 2026-12-20. This document describes the deployed environment and distinguishes verified settings from controls that still require verification. Do not treat a command example as evidence that a resource exists.

## 1. Deployed environment

| Component | Verified value |
|---|---|
| Google Cloud project | `football-prediction-2026` |
| Cloud Run region | `africa-south1` |
| API service | `football-prediction-api` |
| API URL | https://football-prediction-api-70537028722.africa-south1.run.app |
| Cloud Run Job | `football-prediction-daily` |
| Job entry point | `python -m app.jobs.run_daily` |
| Scheduler job | `football-prediction-daily-trigger` |
| Scheduler location | `europe-west1` |
| Scheduler cron/timezone | `0 */3 * * *`, `Africa/Lagos` |
| Storage | Firestore, database `(default)` |
| Runtime service account | `football-prediction-api@football-prediction-2026.iam.gserviceaccount.com` |
| Firebase Hosting | https://football-prediction-2026.web.app |
| API image | `africa-south1-docker.pkg.dev/football-prediction-2026/football-prediction/api@sha256:65850fc545d44ffb694783d3b6d7f27b0db80a467672933d673839df6fd85748` |

The API and Job use the same immutable image digest. The API's active revision at the time of deployment was `football-prediction-api-00008-9zg`.

The 2026-12-20 21:00 WAT scheduled execution (`football-prediction-daily-xv29v`) completed successfully at 21:09:25 WAT. Cloud Run reported `Completed=True`, `succeededCount=1`, and a 9m20s runtime. The task reported `Succeeded` with zero retries. This proves execution success, not the number of new forecasts published by that particular run.

## 2. Scheduler operation

The existing Scheduler job is enabled and configured to trigger the Cloud Run Job every three hours at 00:00, 03:00, 06:00, 09:00, 12:00, 15:00, 18:00 and 21:00 Nigeria time.

To inspect it in PowerShell:

```powershell
gcloud.cmd scheduler jobs describe football-prediction-daily-trigger --location=europe-west1 --project=football-prediction-2026 --format="yaml(state,schedule,timeZone,lastAttemptTime,scheduleTime,httpTarget)"
```

If a schedule change is explicitly intended, update this existing job; do not create a duplicate:

```powershell
gcloud.cmd scheduler jobs update http football-prediction-daily-trigger --location=europe-west1 --project=football-prediction-2026 --schedule="0 */3 * * *" --time-zone="Africa/Lagos"
```

A Scheduler `lastAttemptTime` proves a trigger attempt. Confirm the corresponding Cloud Run execution and task status before calling a run successful:

```powershell
gcloud.cmd run jobs executions list --job=football-prediction-daily --project=football-prediction-2026 --region=africa-south1 --limit=5
gcloud.cmd run jobs executions tasks list --execution=EXECUTION_NAME --project=football-prediction-2026 --region=africa-south1
gcloud.cmd run jobs executions describe EXECUTION_NAME --project=football-prediction-2026 --region=africa-south1 --format="yaml(status)"
```

The daily job performs factual ingestion, model evaluation, candidate generation, governed publication and performance materialization. A successful execution does not by itself prove that new forecasts were published. Inspect the execution's structured summary/logs for source counts, eligible candidates, selected count, newly published count and rejection reasons.

## 3. Public API and website verification

```powershell
Invoke-RestMethod "https://football-prediction-api-70537028722.africa-south1.run.app/health"
Invoke-RestMethod "https://football-prediction-api-70537028722.africa-south1.run.app/api/v1/api/v1/forecasts/today" | ConvertTo-Json -Depth 8
Invoke-RestMethod "https://football-prediction-api-70537028722.africa-south1.run.app/api/v1/api/v1/forecasts/by-date?match_date=2026-12-29" | ConvertTo-Json -Depth 8
```

The website's date selector queries `/api/v1/forecasts/by-date?match_date=YYYY-MM-DD`. The `today` route is keyed to the forecast publication date; it is not a list of fixtures kicking off today. The by-date route is keyed to the actual match date.

The production API middleware permits only explicitly allowlisted read-only paths. Do not assume development diagnostics such as `/docs`, `/openapi.json`, `/api/v1/system/data-health` or `/api/v1/system/model-status` are public. `/ready` exists in application code but is not currently included in the production public-path allowlist; use a controlled/internal check or explicitly review the exposure before changing that policy.

The production frontend must be built with:

```powershell
cd apps/web
$env:VITE_API_BASE_URL="https://football-prediction-api-70537028722.africa-south1.run.app"
npm.cmd run build
```

Deploy the built static site only after build success:

```powershell
cd ../..
firebase.cmd deploy --only hosting --project=football-prediction-2026
```

## 4. Image build and controlled deployment

Build from `services/api` and pin deployments to the returned digest, not a mutable tag:

```powershell
cd services/api
gcloud.cmd builds submit --project=football-prediction-2026 --tag=africa-south1-docker.pkg.dev/football-prediction-2026/football-prediction/api:production .
```

After tests and review, deploy the exact approved digest to the API service and update the Job to the same digest. Do not deploy a `:latest` tag as a release identifier. Verify the active service revision and a successful Job execution after deployment. Keep the previous known-good digest available for rollback.

The current deployed digest is recorded in Section 1. No application change is required merely because a scheduled execution completed successfully.

## 5. Security and infrastructure checks still requiring evidence

The repository previously described an external Application Load Balancer and Cloud Armor as required edge controls. Their actual provisioning and attachment have not been verified in the deployment evidence available for this runbook. Do not claim the API is protected by Cloud Armor until the backend attachment and Cloud Run ingress restriction are confirmed.

Run these read-only inspections:

```powershell
gcloud.cmd run services describe football-prediction-api --project=football-prediction-2026 --region=africa-south1 --format="yaml(status.url,spec.template.metadata.annotations,spec.template.spec.serviceAccountName,spec.template.spec.containers)"
gcloud.cmd compute backend-services list --project=football-prediction-2026 --global
gcloud.cmd compute security-policies list --project=football-prediction-2026
gcloud.cmd projects get-iam-policy football-prediction-2026 --format=json
```

Review:
- Cloud Run ingress and authentication posture, including whether the default service URL can bypass an edge policy.
- Whether an external HTTPS load balancer, serverless NEG and Cloud Armor policy actually exist and are attached.
- API and Job service identities and least-privilege Firestore/IAM permissions.
- Exact CORS origin configured on the API; it should be limited to the production website origin.
- Secret handling; do not commit service-account keys or put private credentials in Vite variables.
- Resource limits, concurrency, maximum instances and job timeout/retry configuration.

The API is designed as a public read-only service. Its production route guard rejects non-GET/HEAD methods and non-allowlisted paths. Production docs/OpenAPI routes are disabled. This is application-level protection, not a substitute for edge rate limiting.

## 6. Firestore durability and recovery

The production Job and API use Firestore `(default)`. Emulator tests in CI are not proof of production backups or recoverability.

Verify existing backup schedules and PITR state before enabling paid options or creating duplicate schedules:

```powershell
gcloud.cmd firestore backups schedules list --project=football-prediction-2026 --database="(default)"
gcloud.cmd firestore databases describe --project=football-prediction-2026 --database="(default)" --format=yaml
```

If billing, region support and IAM permit, configure an appropriate managed backup schedule and PITR after confirming the cost and current database configuration. Then perform a restore drill into a separate database ID; never use the live database as the first restore target. Verify restored source observations, evaluations, candidate archive, published forecasts and performance snapshots, plus IAM and Security Rules. Record the drill date and evidence here.

## 7. Monitoring and alerting

Monitoring must cover more than process liveness:
- API availability, latency and 5xx rate.
- Cloud Run Job failures, retries and missed Scheduler triggers.
- Repeated source fetch failures, stale source snapshots and zero newly ingested fixtures.
- Zero eligible candidates or zero newly published forecasts, with the distinction between a legitimate low-fixture day and a pipeline fault.
- Model evaluation and performance materialization failures.
- Firestore errors and backup/restore failures.

The application has a storage-aware `/ready` handler, but the production route guard currently blocks it. Do not build an uptime check against it until the access path is deliberately approved. A future change can expose a minimal readiness response through a controlled route or private monitoring path.

## 8. Forecast and data limitations

The OpenFootball datasets are community-maintained factual sources, not a guaranteed live data service. Fetch recency is not upstream update recency. The configured European catalogue currently contains eight competitions and four season URLs per competition (2023-24 through 2026-27); availability and completeness differ by competition and date.

A three-hour refresh cannot create missing source fixtures. The publisher selects no more than ten safe candidates and must publish fewer when evidence is insufficient. It must never manufacture fixtures, alter dates, duplicate records or weaken model/freshness/probability gates to reach ten.

The 2026-12-20 production log excerpt verified one earlier run with 35/35 sources successful and 10 forecasts published for that forecast date. Those 10 forecasts were distributed across future match dates. A later 21:00 scheduled execution completed successfully, but its publication count was not separately verified. Model promotion is not proof of prospective accuracy; report performance only from immutable published forecasts settled against trusted final results.

## 9. Operational completion checklist

- [x] API deployed to Cloud Run with a pinned image digest.
- [x] Production Job deployed with the same image digest and Firestore backend.
- [x] Cloud Scheduler enabled for every three hours, Africa/Lagos.
- [x] Scheduled Job execution and task success verified on 2026-12-20 at 21:00 WAT.
- [x] Firebase Hosting deployment and public website verified.
- [x] Public today and match-date forecast API routes verified.
- [ ] Verify Cloud Run ingress and whether direct service URL bypasses edge controls.
- [ ] Verify external load balancer and Cloud Armor attachment, or document an accepted alternative.
- [ ] Verify least-privilege IAM for API, Job and Scheduler identities.
- [ ] Verify CORS configuration and security headers on the live API.
- [ ] Verify Firestore backup schedule and PITR state; perform a restore drill to a separate database.
- [ ] Configure and test uptime checks and actionable alerts.
- [ ] Document and test rollback to the previous known-good API/Job image.
- [ ] Build a meaningful prospective settled-forecast sample and publish honest calibration/performance reporting.

A deployment is not operationally complete until the unchecked items have evidence. Keep all forecast integrity gates enabled throughout hardening.
