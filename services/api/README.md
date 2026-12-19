# Forecast API

The API serves the public forecasting website. There is no admin dashboard or manual publishing workflow.

## Local development

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## Autonomous data ingestion

```bash
python -m app.jobs.daily_pipeline
```

The initial adapter reads OpenFootball CC0 factual fixtures/results and stores normalized matches plus source checksums in SQLite. It does not ingest external predictions. The source repositories are community-maintained and do not promise live-score coverage, so the production pipeline must check source freshness and competition coverage before generating or publishing any forecast.

The public forecast endpoint returns only append-only records created by the separate governed publication stage. Candidate forecasts are archived privately first; passing historical model gates alone does not automatically publish them.

## Model comparison and governance

The forecasting engine evaluates four independent candidate families: Poisson, Dixon–Coles, Elo and multinomial logistic regression. Rolling-origin evaluation excludes all same-day and future results for each target date and reports Brier score and log loss against a historical-frequency baseline.

Candidate eligibility is deliberately conservative: separate rolling and later walk-forward holdout windows must each contain at least 300 evaluated matches and 30 distinct target dates, improve Brier score over the matched baseline by at least 1%, and have no worse log loss than baseline. The 2026-12-12 historical audit found Poisson, Dixon–Coles and Elo eligible under these internal 1X2 gates; logistic ML was not eligible. These findings do not establish production-grade prospective accuracy. Publication remains conditional on fresh sources, future fixture dates, valid promoted-model probabilities and conflict-free fixtures.

## Running an evaluation from the locally collected database

After ingestion has populated the SQLite database, run:

```bash
python -m app.jobs.evaluate_models
```

This performs chronological rolling and walk-forward holdout evaluation, applies the configured governance gates, and stores the report. The development-only API exposes the latest result at `/api/v1/system/model-status`; production blocks `/api/v1/system/*` routes. The separate daily job archives a reserve pool of candidate forecasts, publishes up to ten that pass all publication checks, and materializes settled-forecast performance. The forecast calendar uses Nigeria time (WAT, UTC+1) to match the Cloud Scheduler timezone. Model evaluation itself does not publish forecasts.

The candidate set also includes a dependency-free multinomial logistic-regression model trained on historical team form, goals-for/against, league scoring averages and Elo difference. Every training example is built from matches dated strictly before that example. The model requires a minimum training sample and all three outcome classes; otherwise it returns no forecast. It is evaluated separately and is not automatically blended with the scoreline models.

The development-only `GET /api/v1/system/model-status` endpoint exposes the most recent stored evaluation and promotion-gate decision. Production exposes only `/health`, `/api/v1/forecasts/today` and `/api/v1/public/status`; `/api/v1/system/*` routes are blocked by the production route allowlist. A candidate passing a backtest is not, by itself, sufficient to publish public forecasts.

## Persistent production storage

SQLite remains the default for local development. The API and ingestion/evaluation jobs now also support Google Cloud Firestore when `FOOTBALL_STORAGE_BACKEND=firestore` is set. Firestore uses Application Default Credentials; do not place service-account keys in source control. See [Cloud Run deployment](../../docs/CLOUD_RUN_DEPLOYMENT.md) for the intended scheduled-job architecture. Cloud Run, Cloud Scheduler and Firebase Hosting are deployed for the current production environment; verify live configuration before changing infrastructure.

## Verification status

The repository CI runs backend unit tests, a frontend production build, Firestore Emulator storage integration tests and Firestore Security Rules tests. These checks have passed on the current development branch. Emulator success does not verify a hosted Firestore project, Cloud Run, hosting, IAM, backups or production traffic. See [the engineering readiness audit](../../docs/READINESS_AUDIT.md) for the verified historical audit results and remaining release blockers.
