# Independent prediction boards — production deployment

This document is a deployment checklist, not approval to deploy. The original public forecast service and daily job must remain unchanged.

## Preconditions

1. Merge the independent-board pull request only after all GitHub Actions checks pass, including the Firestore emulator test.
2. Run the provider smoke tests from Cloud Run using the official APIs and confirm that each provider returns valid, timezone-aware fixtures for the same selected date.
3. Confirm the selected paid plans and commercial display/storage rights:
   - API Dados Futebol ULTRA or MEGA. The current catalogue advertises 37 competitions and the adapter deliberately caps at 60 fixtures per date.
   - Betminer Ultra (commercial apps/sites); the Ultra rate limit is needed to finish the bounded per-fixture correct-score requests inside the job timeout.
   - ExactScore AI attribution link and 18+ page notice.
   - Forebet is not included: no official API or automated-collection permission has been verified. Do not scrape its public pages.
4. Create the two RapidAPI secrets in Google Secret Manager. Never commit keys or paste them into GitHub source.
5. Provision and test the external HTTPS load balancer and Cloud Armor rate controls required by `docs/READINESS_AUDIT.md` before exposing the new public API endpoints. Do not change Cloud Run ingress or remove public invocation until the load balancer is fully working.

## Secret Manager

Create these secret names in project `football-prediction-2026`:

- `api-dados-rapidapi-key`
- `betminer-rapidapi-key`

Add secret versions from protected local files and remove those temporary files immediately after upload. Grant the existing Cloud Run service account `football-prediction-api@football-prediction-2026.iam.gserviceaccount.com` the `roles/secretmanager.secretAccessor` role on these two secrets only.

All three jobs require `INDEPENDENT_BOARDS_ENABLED=true`. The default is `false`, so creating a job does not activate collection, publication or settlement. Keep it false until Cloud Armor checks are complete.

For the first live API smoke test, set `INDEPENDENT_BOARDS_ENABLED=true` and `INDEPENDENT_BOARDS_DRY_RUN=true`. The agreement job may retain provider observations for audit but will not publish; the high-confidence job will not store snapshots; the settlement job will not write settlement events. Review provider counts, errors, fixture identity matches and would-publish/would-settle counts before changing dry-run to false.

The agreement job reads:
- `API_DADOS_RAPIDAPI_KEY`
- `BETMINER_RAPIDAPI_KEY`
- The board calendar is fixed to `Africa/Lagos` to match the website's Nigeria date navigation.

## Provider coverage and request budget

The agreement board is the intersection of fixtures for which all three approved
providers return a valid pre-match score. API Dados is the canonical fixture list and
currently advertises 37 competitions; the adapter fails closed above 60 scheduled
fixtures on any selected date rather than silently truncating the comparison. Therefore
this first release must not be advertised as hundreds of matches every day. It will show
only the verified overlap, which may be much smaller.

At the 60-fixture cap, the seven-date window and twice-daily cadence use at most about
25,620 API Dados requests per 30-day month (60 score requests plus one fixture-list
request for each date/run). This fits its current 30,000-request ULTRA tier with a
limited buffer; monitor usage before changing cadence or cap. Betminer Ultra provides
the required 10 requests/second rate limit for the bounded per-fixture calls. ExactScore
AI is free, read-only and rate-limited to 120 requests/minute. Published plan prices
and quotas can change; verify them at subscription time.

No secret is required for ExactScore AI.

## Separate Cloud Run Jobs

Use the same reviewed API image as the existing daily job, in `africa-south1`, with the existing dedicated service account, 1 CPU, 1 GiB memory, one task, and a 60-minute task timeout. Do not modify `football-prediction-daily`.

Create these separate jobs:

| Job | Entrypoint | Purpose |
|---|---|---|
| `football-prediction-agreement` | `python -m app.jobs.run_independent_agreement` | Fetch the next seven local dates and publish only unanimous 3/3 exact scores. Requires the two Secret Manager keys. |
| `football-prediction-high-confidence` | `python -m app.jobs.generate_high_confidence` | Generate internal 1X2 candidates using walk-forward holdout calibration and independent publication gates. |
| `football-prediction-independent-settlement` | `python -m app.jobs.settle_independent_predictions` | Append separate result events for completed fixtures using fresh, conflict-filtered OpenFootball results. |

The three jobs write only to the independent collections/tables. They do not call or update the original publication workflow.

## Cloud Scheduler cadence

Create separate triggers in the supported scheduler region `europe-west1`, timezone `Africa/Lagos`:

| Trigger | Schedule | Reason |
|---|---|---|
| `football-prediction-agreement-trigger` | `45 0,12 * * *` | Twice-daily seven-day collection. This keeps estimated API Dados usage below its monthly quota; do not change to every three hours without measuring usage. |
| `football-prediction-high-confidence-trigger` | `15 */3 * * *` | Runs after the existing three-hour ingestion/evaluation job. |
| `football-prediction-independent-settlement-trigger` | `30 */3 * * *` | Checks completed results after ingestion. |

Use the same authenticated Cloud Run Jobs execution pattern as the existing daily trigger. Give the Scheduler service account only the permission needed to execute these three jobs.

## Verification after deployment

1. Run each job once manually and inspect the structured result.
2. Agreement job must report all three provider counts, zero provider errors, and only publish records with three distinct providers and the same score. A missing key or provider failure must result in zero publications.
3. High-confidence job must report its calibration source, evaluated sample counts, distinct target dates, and withheld reasons. Every supporting model must pass its per-outcome calibration gate using at least 300 settled samples across at least 30 distinct dates. Repeated daily snapshots of one fixture count only once in the settled-archive fallback. It may correctly publish zero selections until the gates pass.
4. Settlement job must only settle results that match trusted completed fixtures. Unmatched or ambiguous fixtures remain pending.
5. Verify the new GET endpoints return only the selected date, latest agreement version, and joined settlement status.
6. Verify `/independent` on Firebase Hosting, including the 18+ entry notice, calendar shortcuts, provider attribution links, and green/red result indicators.
7. Confirm the original forecast page, existing daily job, three-hour scheduler, and original forecast archive are unchanged.

## Rollback

Disable only the three new Scheduler triggers and the three new Cloud Run Jobs. Do not roll back or delete the original API service, forecast collections, or daily job. The independent collections are isolated and can remain archived for audit.
