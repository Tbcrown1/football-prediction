# Engineering readiness audit

Last reviewed: 2026-12-11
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

## Findings and remaining blockers

### High priority

1. **Latest full CI is still pending.** The API unit-test job passed on commit `ab71549cf4f96c85925a3228d703378a3a2cb84e` (GitHub Actions run 48690729991). After that run, the frontend performance view and a frontend production-build CI job were added. GitHub returned no workflow run for the newer head, so the latest combined API + frontend checks remain unverified.
2. **Firestore forecast-performance evaluation is not implemented.** The evaluator explicitly returns unavailable for Firestore. Do not use this endpoint as a production performance dashboard with Firestore until a tested materialized evaluation design is added.
3. **No live production environment exists yet.** No Cloud project, Firestore database, Artifact Registry, Cloud Run service/job, Scheduler or hosting environment has been provisioned or verified.
4. **No model has demonstrated production-grade performance.** Real collected historical data, sufficiently large chronological rolling and holdout samples, calibration, and baseline improvement are required. Publishing remains disabled.
5. **The public data source is not a guaranteed live fixture/results feed.** Competition coverage, freshness and completeness must be checked continuously. Missing leagues and stale fixtures must remain withheld.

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
- The four model families have comparable chronological evaluation where applicable; unsupported families are clearly excluded.
- Rolling and independent holdout sample thresholds pass against matched historical baselines.
- Competition-level reporting has enough matched samples and calibration is acceptable.
- Firestore performance reporting is implemented and tested if Firestore is the selected backend.
- Deployment, IAM, CORS, secrets, backups, monitoring, rate limiting and rollback are verified.
- Public API responses expose only approved published forecasts; candidate archive data remains private.

## Recommended finalization path

1. Run the complete API unit suite and frontend production build locally in VS Code, and obtain a green combined GitHub Actions run for the latest branch head.
2. Fix every failure and obtain a green GitHub Actions run for the exact branch head.
3. Optimize repeated ML training and finish the public performance/archive views.
4. Select and configure the production storage and hosting services; run staging integration tests first.
5. Review the draft pull request and merge only after the release gates are met.
6. Deploy to staging, validate ingestion and monitoring, then decide separately whether any model has earned permission to publish forecasts.

This audit is based on repository code and available GitHub workflow metadata. It is not a claim that tests, cloud deployment, production security review or predictive accuracy have been independently verified.
