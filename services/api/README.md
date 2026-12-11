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
