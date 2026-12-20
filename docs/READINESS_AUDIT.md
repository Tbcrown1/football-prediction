# Engineering readiness audit

Last reviewed: 2026-12-20  
Repository: `Tbcrown1/football-prediction`  
Production project: `football-prediction-2026`

## Current decision

**Engineering status: deployed and operational, with production-hardening tasks still open.**

**Forecast status: experimental probabilities; prospective accuracy is not yet established.**

The API, scheduled Cloud Run Job, Cloud Scheduler trigger and Firebase-hosted website are live. The public forecast endpoints return immutable, governed records. The system must not be described as fully operationally hardened until edge protection, IAM, backups/recovery, monitoring and rollback have been verified.

## Verified production state

- Website: https://football-prediction-2026.web.app
- API: https://football-prediction-api-70537028722.africa-south1.run.app
- Cloud Run API service: `football-prediction-api`, region `africa-south1`.
- Cloud Run Job: `football-prediction-daily`, entry point `python -m app.jobs.run_daily`.
- Production storage: Firestore `(default)`.
- Scheduler: `football-prediction-daily-trigger`, location `europe-west1`, enabled, cron `0 */3 * * *`, timezone `Africa/Lagos`.
- API and Job deployed image: `sha256:65850fc545d44ffb694783d3b6d7f27b0db80a467672933d673839df6fd85748`.
- API active revision after deployment: `football-prediction-api-00008-9zg`.
- Frontend deployment and weekday/date selector were verified by the owner.
- Public `/forecasts/today` and `/forecasts/by-date` endpoints were verified. Ten forecasts were returned across upcoming match dates; the 2026-12-29 date query returned two records during verification.

### Scheduled execution evidence

The automatic 21:00 WAT execution on 2026-12-20 was `football-prediction-daily-xv29v`. Cloud Run reported:
- Started at 20:00:05 UTC.
- Completed at 20:09:25 UTC.
- `Completed=True`, `succeededCount=1`.
- Task state `Succeeded`, zero retries.
- Runtime approximately 9m20s.

This confirms the scheduler-triggered task completed. It does not independently establish the number of newly published forecasts in that execution.

A separate earlier execution on 2026-12-20 had a structured summary showing 35/35 sources successful, 12,819 matches seen/upserted, Poisson governance eligible, 50 candidates generated, and 10 forecasts already published for the forecast date. Its `newly_published_count` was zero because the records already existed. The public API subsequently returned ten published forecasts across future fixture dates. Do not misrepresent these as ten matches on one date or as ten newly inserted by the later run.

## Implemented safeguards

- Four candidate model families: Poisson, Dixon–Coles, Elo and multinomial logistic regression where training data permits.
- Chronological rolling and walk-forward holdout evaluation; each target uses only earlier results.
- Model promotion gates require at least 300 evaluated matches and 30 distinct target dates in each evaluation window, at least 1% Brier improvement over the matched baseline, and no worse log loss.
- Publication is separate from model promotion and checks evaluation recency, fresh source snapshots, fixture provenance, future match dates, probability validity and fixture/team conflicts.
- Candidate generation uses a bounded reserve pool; publication is capped at ten.
- Published records are append-only and idempotent for the same publication identity. Corrections must be separately versioned and auditable.
- Production API disables docs/OpenAPI, rejects non-GET/HEAD requests and permits only explicitly allowlisted read-only paths.
- Firestore emulator integration and Security Rules tests run in CI.
- The public website uses a match-date endpoint and displays the selected date's published forecasts.

## Data-source and accuracy limitations

The factual source catalogue includes eight European competitions (English Premier League, English Championship, German Bundesliga, Spanish La Liga, Italian Serie A, French Ligue 1, Dutch Eredivisie and Portuguese Primeira Liga), with configured season URLs from 2023-24 through 2026-27. OpenFootball is community-maintained. Successful retrieval within the freshness window proves fetch recency, not that the upstream dataset was recently updated or complete.

The sources do not guarantee live scores, injuries, lineups or player availability. A three-hour job cannot manufacture missing fixture coverage. The publisher must publish fewer than ten when fewer than ten fixtures pass all gates.

Historical model promotion is not prospective performance evidence. Production performance must be evaluated on immutable published forecasts settled against trusted final results, with calibration and forecast horizon clearly reported. Small or overlapping samples must not be presented as proof of model superiority.

## Open production-hardening work

1. **Edge exposure and rate limiting:** Verify Cloud Run ingress, whether the default Cloud Run URL is directly reachable, and whether an external HTTPS load balancer/serverless NEG/Cloud Armor policy exists and is attached. If no edge policy exists, decide and implement a proportionate protection plan before claiming abuse protection.
2. **IAM:** Review the API runtime, Job runtime and Scheduler service identities. Confirm least-privilege Firestore access and the minimum permission required to execute the Cloud Run Job. Avoid service-account keys.
3. **CORS and headers:** Verify the deployed API allows only the production website origin and emits expected security headers. Firebase Hosting headers are configured in the repository; confirm live responses.
4. **Firestore durability:** Inspect database region, backup schedules and PITR state. Confirm costs and permissions before enabling paid features. Perform a restore into a separate database and verify application records and access controls.
5. **Monitoring:** Configure uptime checks and alerts for API 5xx/latency, failed or missed Job executions, Scheduler errors, source failures/staleness, zero ingested fixtures, zero eligible candidates, failed performance materialization and Firestore errors.
6. **Rollback:** Record the previous known-good image digest and test a controlled rollback of both API service and Job configuration.
7. **Prospective performance:** Continue accumulating immutable published forecasts and trusted settlements. Publish honest sample sizes, calibration and per-horizon metrics; do not claim accuracy until supported by sufficient data.

## Known application exposure detail

The API implements a storage-aware `/ready` endpoint, but the production route allowlist currently includes `/health`, `/api/v1/forecasts/today`, `/api/v1/forecasts/by-date` and `/api/v1/public/status` only. Therefore `/ready` is not publicly reachable in production at this revision. This is a deliberate exposure boundary unless changed through a reviewed patch; do not configure a public uptime check against `/ready` without first approving its exposure or providing a private monitoring path.

## Completion criteria

The engineering task is complete when the seven hardening items above have verifiable evidence, the public endpoints remain read-only and integrity-gated, the scheduled job is reliably completing, and rollback/recovery have been tested. Predictive performance is a continuing measurement process, not something that can be declared complete merely because a model passed historical promotion gates.

No task in this audit authorizes weakening forecast gates, inventing data, overwriting publications, or claiming guaranteed outcomes.
