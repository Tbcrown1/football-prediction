# Engineering readiness audit
\n> **Superseding update — 2026-12-19:** The detailed audit below was written on 2026-12-12 and describes an earlier pre-production state. Since then, append-only governed publication and fixture-integrity filtering have been merged, and the API, daily Cloud Run Job, Cloud Scheduler and Firebase Hosting have been deployed. The latest `main` commit before this follow-up audit was `e3e9af2480d7034763d2a200780e9ffdb041ea54`. The latest daily execution reviewed in this project conversation ingested 23 of 23 sources and stored 8,148 records; model governance selected Poisson. The supplied execution excerpt did not include the final publication result, so the actual number published by that run remains unverified. A follow-up branch is adding a bounded reserve candidate pool and a ten-record publication cap; it must pass CI and be deployed before it is considered live. Production predictive performance is not established until published forecasts settle against trusted results.\n\n
Last reviewed: 2026-12-12
Branch reviewed: `autonomous-ai-pipeline`

## Current decision

**Engineering status: development / pre-production. Not approved for public production launch yet.**

**Prediction status: experimental candidates only. No proven accuracy claim.**

Forecast publishing remains hard-disabled. Candidate forecasts are stored privately in the archive and are not returned by the public forecasts endpoint.

## Improvements completed during this audit

- Archived performance evaluation now validates probability values, including rejection of non-finite values.
- Per-family metrics and matched-sample metrics are separated. Direct model comparisons use only forecast snapshots with valid probabilities from every candidate family.
- Competition comparisons are withheld unless at least 30 matched forecast snapshots are available. The threshold is configurable at the evaluator call.
- The archive now includes the fourth candidate family, multinomial logistic ML, when sufficient training data exists.
- Exact-score metrics are correctly limited to score-matrix models (Poisson and Dixon–Coles); Elo and logistic ML are not falsely reported as exact-score models.
- Tests were extended for four-family comparisons, matched samples, actual-score probability and small-sample competition suppression.
- Ingestion now stores content-addressed match observations separately from the latest-value match table. Source corrections are retained rather than silently erasing prior observations.
- Each observation is bound to the checksum of the exact successful source snapshot. Upcoming fixtures are withheld unless their observation checksum matches the latest successful snapshot for that source.
- The loader selects the latest observation per source/fixture while retaining same-fetch disagreements and cross-source differences for data-quality quarantine.
- Possible rescheduled fixtures (same competition, season and ordered teams appearing on different dates) are reported and withheld from candidate selection and model history until reconciled.
- The Nigeria source catalogue is restricted to the verified OpenFootball seasons 2023-24, 2024-25 and 2025-26; the unavailable 2026-27 URL is no longer generated.
- Source-health tracking preserves the last successful snapshot separately from failed fetch attempts.
- Archived forecast evaluation now uses the same trusted completed-result reconciliation on SQLite and Firestore. Conflicting results and possible rescheduled fixtures cannot be scored as settled outcomes.
- The daily job materializes the latest forecast-performance report in the selected storage backend. The public read-only endpoint serves that snapshot rather than rescanning the full archive on every request.
- Firestore performance evaluation has unit tests and an actual Firestore Emulator integration test covering source snapshot failure preservation, immutable fixture observations, evaluation storage and materialized performance snapshots. The emulator test runs in GitHub Actions; this does not replace a separately provisioned staging/production Firestore project or IAM verification.
- The API container now runs as a non-root UID and retains a writable local data directory for SQLite development.
- Production API mode disables interactive docs/OpenAPI routes, restricts CORS to configured origins and GET requests, and adds baseline security response headers.
- Netlify and Firebase Hosting configurations now emit baseline browser security headers. Production Vite builds require an explicit `VITE_API_BASE_URL`; CI and hosting use `npm ci` with the committed lockfile.
- The deployment guide now requires Cloud Run ingress through an external load balancer with Cloud Armor rate controls, plus instance and resource limits. Those cloud controls have not yet been provisioned.
- A separate `/ready` endpoint now verifies lightweight storage read access and returns HTTP 503 when the configured backend is unavailable; `/health` remains a storage-independent liveness check.
- Firestore database selection is configurable through `FIRESTORE_DATABASE_ID`, enabling isolated restore drills against a restored database. The Firestore client dependency is pinned to 2.34.2.
- Deployment procedures now cover Cloud Armor preview-first throttling, uptime/5xx/job/source-freshness alerts, daily Firestore backups, PITR, and restore into a separate database. These are documented procedures, not provisioned cloud resources.
- The rolling backtest target set is restricted to dates strictly before the later holdout window. The holdout is explicitly walk-forward: earlier holdout results may enter later target histories, but no holdout target date is scored in the rolling window.
- Promotion now requires at least 300 evaluated matches and 30 distinct target dates in each window, at least 1% Brier improvement over the matched baseline in both windows, and log loss no worse than baseline in either window.
- Backtest and holdout reports include exact-score log loss, mean probability assigned to the actual score, and expected-goals MAE alongside 1X2 metrics.
- Elo replays all matches on a calendar date against the same opening ratings, avoiding arbitrary same-day update ordering.
- Holdout ML training is cached per competition/month; each fixture still receives features built only from results strictly before its target date.
- A manually triggered **Historical Model Audit** GitHub Actions workflow now runs ingestion, evaluation and unpublished candidate generation against public OpenFootball data, then uploads a JSON report artifact. It does not deploy or publish forecasts.

## Real-data audit results (2026-12-12)

The Historical Model Audit completed successfully on workflow run [48986503770](https://github.com/Tbcrown1/football-prediction/actions/runs/48986503770). Its `historical-model-audit` artifact was uploaded successfully.

- Ingestion: **23 sources succeeded, 0 failed**; 8,148 fixture records were read and stored.
- Data-quality report: 8,148 valid fixture groups; 6,504 completed results; 1,070 future unplayed fixtures; no duplicate groups, conflicting results, possible reschedules or invalid score/identity records were reported.
- Freshness: all 23 configured source snapshots passed the freshness gate; no fixture was marked stale, unknown-source or absent from its latest successful source snapshot.
- Evaluation: rolling window covered 4,363 scored matches across 479 target dates; the later walk-forward holdout covered 1,209 matches across 132 target dates (2026-01-09 through 2026-09-20). The target-date windows were disjoint and same-day results were excluded.
- Poisson was the selected eligible candidate. Its 1X2 Brier score improved **7.56%** over its matched baseline in rolling evaluation and **6.39%** in holdout; log loss was also better than baseline in both windows. Holdout outcome accuracy was 55.67%.
- Dixon–Coles and Elo also passed the configured 1X2 promotion gates; logistic ML did not. Poisson had the best holdout Brier score among the eligible candidates.
- Poisson's top exact-score forecast matched the result in 170 of 1,209 holdout matches (**14.06%**). This is a historical diagnostic, not a guarantee or a standalone production acceptance threshold. Holdout expected-goals MAE was 0.943 home goals and 0.824 away goals.
- The run generated and archived 10 unpublished candidate forecasts. **Zero had settled** against a trusted final result at audit time, so the live archive still provides no real-world forecast-performance sample.
- The report explicitly records `publishing_enabled: false`. Candidate eligibility is an internal evaluation result only; it did not deploy a model or enable public forecasts.

The run used an ephemeral SQLite database and public OpenFootball files. It does not verify Firestore, cloud deployment, complete league coverage, or a commercial-grade live results feed. The holdout ends on 2026-09-20, so current-season coverage and the recency of completed results remain important limitations.

## Findings and remaining blockers

### High priority

1. **Latest repository CI passed.** GitHub Actions run [48998675054](https://github.com/Tbcrown1/football-prediction/actions/runs/48998675054) on commit `fe7f4631bf2f02bcd96b0410f0e0ec8b3f159a63` completed successfully. The backend unit-test job, frontend production build and Firestore Emulator integration/security-rules job all passed. The associated pull-request checks also passed. This verifies CI and emulator behavior, not a hosted cloud deployment.
2. **Firestore application paths have emulator coverage.** The real SDK integration test exercises source snapshot failure preservation, immutable source observations and revisions, model-evaluation persistence and materialized performance snapshots. Separate Rules Unit Testing checks public reads of published forecasts and denies client writes and access to operational collections. A hosted staging project, IAM review and restore drill remain outstanding.
3. **No live staging or production environment exists.** No Cloud project, hosted Firestore database, Artifact Registry, Cloud Run service/job, Scheduler, external load balancer, Cloud Armor policy or production hosting environment has been provisioned or verified. The Dockerfile has been inspected but an actual image build has not been verified.
4. **No model has demonstrated production-grade prospective performance.** The historical audit found three model families eligible under internal 1X2 gates, but the ten archived candidate forecasts had zero trusted settlements at audit time. A meaningful live forecast sample, ongoing calibration review and reliable current data are still required. Publishing remains disabled.
5. **The public data source is not a guaranteed live fixture/results feed.** The 72-hour gate measures successful fetch recency, not the underlying dataset's own update time. Competition coverage and completeness are not guaranteed. Source-snapshot checksums prevent fixtures removed from a newer successful snapshot from remaining eligible solely because an old record remains archived; they do not prove that the upstream data itself is current.

### Medium priority

1. The logistic ML candidate can be absent when its training history is too small or does not contain all outcome classes. This is expected and must be visible in coverage reports.
2. Daily candidate generation now fits one logistic ML candidate per competition and reuses it across that day's fixtures. This removes repeated per-fixture training in the daily generation path.
3. Forecast performance is based on archived forecast snapshots. Repeated forecasts of the same fixture at different forecast dates are separate forecast events; any future public comparison should segment or label forecast horizon rather than treat those events as independent matches.
4. The public website now includes a matched-sample archived-performance table. A full settled-forecast archive with fixture-level drill-down, forecast-horizon segmentation and calibration visualizations remains future work.
5. Production operations still need alerting, backups/restore testing, source-failure monitoring, rate limiting/abuse controls and a documented rollback procedure.
6. A final deployment review must verify the frontend API base URL and production CORS origin together. Local development defaults are not production configuration.

## Release gates

Do not enable public forecast publishing until all of the following are evidenced:

- CI passes on the exact release commit.
- API and frontend production builds pass.
- Storage, ingestion and forecast generation have integration tests against the chosen production backend.
- Forecast archive writes are immutable and result settlement is idempotent.
- All four model families have rolling evaluation and the independent chronological holdout where sufficient history exists; ML is omitted when training requirements are not met.
- Rolling and independent holdout sample thresholds pass against matched historical baselines.
- Competition-level reporting has enough matched samples and calibration is acceptable.
- Firestore storage and Security Rules integration tests pass against the local emulator in CI; a separate hosted staging Firestore integration run and least-privilege IAM verification are still required if Firestore is the selected backend.
- Deployment, IAM, CORS, secrets, backups, monitoring, rate limiting and rollback are verified.
- Public API responses expose only approved published forecasts; candidate archive data remains private.

## Recommended finalization path

1. Keep the development branch as the release candidate; do not repeat already-passing local installs or test suites without a code change or a specific failure to investigate.
2. When the owner is ready to authorize cloud spending and account access, provision a separate staging Google Cloud project, Firestore database and staging frontend/API. Keep publishing disabled.
3. Execute the daily pipeline in staging and verify current-source coverage, generated candidate archives, trusted result settlement, performance snapshots, IAM, backups/restore, monitoring, edge rate limits and rollback.
4. **Completed 2026-12-12:** the Historical Model Audit ran against public data and its report was inspected. Poisson, Dixon–Coles and Elo passed the configured 1X2 eligibility gates, but the ten archived candidate forecasts had not settled at audit time. Continue collecting immutable forecasts and evaluate them against trusted final results before any public release decision.
5. Reconcile the draft pull request's description and review the complete change set before deciding whether to mark it ready and merge. No merge is implied by this audit.
6. Deploy to staging first. Production deployment and any public forecast publishing require separate explicit release approval after the gates are evidenced.

This audit is based on repository code and available GitHub workflow metadata. It is not a claim that tests, cloud deployment, production security review or predictive accuracy have been independently verified.
