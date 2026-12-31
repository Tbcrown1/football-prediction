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

## Models and publication

Seven methods are back-tested and gated; see [the project README](../../README.md). To evaluate the locally collected database:

```bash
python -m app.jobs.evaluate_models
```

Production exposes only `/health`, `/api/v1/forecasts/today`, `/api/v1/forecasts/by-date` and `/api/v1/public/status`.

## Persistent production storage

SQLite remains the default for local development. The API and ingestion/evaluation jobs now also support Google Cloud Firestore when `FOOTBALL_STORAGE_BACKEND=firestore` is set. Firestore uses Application Default Credentials; do not place service-account keys in source control. See [the deploy guide](../../docs/DEPLOY.md). Cloud Run, Cloud Scheduler and Firebase Hosting are deployed for the current production environment; verify live configuration before changing infrastructure.

## Verification

CI runs the backend tests, a frontend build, and Firestore emulator and security-rules tests. Passing CI does not verify the hosted project.
