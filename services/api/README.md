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

The public forecast endpoint deliberately returns no picks until the full chronological backtest, calibration and publication gates are implemented and validated.

## Model comparison and governance

The forecasting engine now evaluates separate Poisson, Dixon–Coles and Elo candidates. Rolling-origin evaluation excludes all same-day and future results for each target date and reports Brier score and log loss against a historical-frequency baseline.

Candidate promotion is deliberately conservative: the backtest must be chronological, contain at least 300 evaluated matches by default, and improve Brier score over baseline by at least 1%. If no candidate qualifies, publishing remains disabled. The current Dixon–Coles correction parameter is provisional and has not been fitted per league. No model has yet earned production promotion.

## Running an evaluation from the locally collected database

After ingestion has populated the SQLite database, run:

```bash
python -m app.jobs.evaluate_models
```

This performs a chronological model comparison, applies conservative promotion gates, and stores the report. The public API exposes the latest result at `/api/v1/system/model-status`. Publishing remains disabled regardless of evaluation outcome until the separate publication, result-settlement and operational safety pipeline is implemented.

The candidate set also includes a dependency-free multinomial logistic-regression model trained on historical team form, goals-for/against, league scoring averages and Elo difference. Every training example is built from matches dated strictly before that example. The model requires a minimum training sample and all three outcome classes; otherwise it returns no forecast. It is evaluated separately and is not automatically blended with the scoreline models.

The public `GET /api/v1/system/model-status` endpoint exposes the most recent stored evaluation and promotion-gate decision. It always reports `publishing_enabled: false` in this development phase; a candidate passing a backtest is not, by itself, sufficient to enable public forecasts.

## Persistent production storage

SQLite remains the default for local development. The API and ingestion/evaluation jobs now also support Google Cloud Firestore when `FOOTBALL_STORAGE_BACKEND=firestore` is set. Firestore uses Application Default Credentials; do not place service-account keys in source control. See [Cloud Run deployment](../../docs/CLOUD_RUN_DEPLOYMENT.md) for the intended scheduled-job architecture. Cloud resources have not been created or deployed.
