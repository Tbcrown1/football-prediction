# Football Prediction AI

An autonomous football forecasting platform. It collects permitted public football facts, builds its own match database, evaluates independent statistical and machine-learning models, and publishes only forecasts that pass data-quality, model-governance and fixture-integrity gates.

## Product scope

- Autonomous collection of public fixtures and historical results.
- Independent modelling; no copied predictions, tips or scorelines from rival prediction websites.
- Up to 10 governed forecasts per forecast date from a larger reserve pool. Fewer are published when fewer than 10 fixtures pass every check.
- 1X2 probabilities, scoreline distributions, expected goals, goal totals and BTTS where supported by the selected model.
- Append-only forecast publication and separate trusted-result reconciliation.
- Chronological backtesting, calibration diagnostics, model versioning and performance reporting.
- No administrator dashboard, manual match selection or manual forecast publishing.

A target of 10 is a cap and an operational goal, not a reason to invent fixtures, duplicate forecasts, or bypass safety gates. Ten forecasts across several future match dates do not mean ten fixtures exist on every individual date.

## Production deployment (verified 2026-12-20)

- Public website: https://football-prediction-2026.web.app
- Public API: https://football-prediction-api-70537028722.africa-south1.run.app
- Google Cloud project: `football-prediction-2026`
- Cloud Run region: `africa-south1`
- API service: `football-prediction-api`
- Scheduled job: `football-prediction-daily`
- Scheduler trigger: `football-prediction-daily-trigger`, in `europe-west1`
- Schedule: `0 */3 * * *`, timezone `Africa/Lagos` (00:00, 03:00, 06:00, 09:00, 12:00, 15:00, 18:00 and 21:00 WAT)
- Production storage: Firestore, database `(default)`
- Deployed API image digest: `sha256:65850fc545d44ffb694783d3b6d7f27b0db80a467672933d673839df6fd85748`

The 21:00 WAT scheduled execution on 2026-12-20 completed successfully: one task succeeded, zero retries, and execution completed in 9m20s. A separate earlier run on the same date recorded 35/35 source fetches successful and 10 forecasts published for that forecast date. The later execution's task success is verified; its publication count has not been independently read from its logs.

The public API's `/forecasts/today` and `/forecasts/by-date` responses were verified. The API returned 10 published forecasts across future match dates, not ten fixtures on one common match date. The date-specific endpoint returned two forecasts for 2026-12-29 during verification.

## Architecture

- `apps/web`: React + TypeScript + Vite public website.
- `services/api`: Python + FastAPI ingestion, storage and forecasting services.
- `services/api/app/ingestion`: adapters for permitted public factual football datasets.
- `services/api/app/models`: independent statistical model primitives.
- Local development storage: SQLite.
- Production storage and execution: Firestore, Cloud Run API and Cloud Run Job, Cloud Scheduler, Firebase Hosting.

## Data-source policy and limitations

The configured factual data adapters use OpenFootball repositories:
- `openfootball/football.json` for selected European league fixtures and results.
- `openfootball/world` for Football.TXT datasets, including historical Nigerian league seasons.

The current verified European catalogue covers the English Premier League, English Championship, German Bundesliga, Spanish La Liga, Italian Serie A, French Ligue 1, Dutch Eredivisie and Portuguese Primeira Liga, with configured seasons 2023-24 through 2026-27.

These are community-maintained datasets, not guaranteed live fixture or score feeds. A recent successful fetch proves when this application last retrieved a source file; it does not prove when the upstream publisher last updated that file or that a competition is complete. The sources do not reliably provide live scores, injuries, confirmed lineups or player availability. The system must withhold forecasts when evidence is stale, missing or ambiguous. Football-Data.co.uk is intentionally excluded from automated AI training because its fair-use notice restricts automated commercial/AI-training use.

## Model governance and forecast integrity

The engine evaluates Poisson, Dixon–Coles, Elo and multinomial logistic-regression candidates when each has sufficient data. Chronological rolling and later walk-forward holdout windows keep each target forecast limited to results strictly before its target date. Promotion requires, in each window, at least 300 evaluated matches and 30 target dates, at least 1% Brier-score improvement over the matched baseline, and log loss no worse than baseline.

Publication is a separate gate. It checks evaluation recency, source freshness and fixture provenance, future match dates, valid probability vectors, and conflicting fixture/team identities. The publisher selects at most 10 safe fixtures. Repeated executions are idempotent for the same publication identity. Previously published records are not silently rewritten; a correction must be separately versioned and auditable.

Passing historical model gates does not establish prospective accuracy. Performance claims require a meaningful sample of published forecasts settled against trusted final results. Never describe probabilities as guarantees.

## Development

### Web

```bash
cd apps/web
npm install
npm run dev
```

### API

```bash
cd services/api
python -m venv .venv
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Run local ingestion and evaluation from `services/api`:

```bash
python -m app.jobs.daily_pipeline
python -m app.jobs.evaluate_models
```

Run API tests:

```bash
cd services/api
PYTHONPATH=. python -m pytest tests -q
```

The local SQLite database defaults to `services/api/data/football.sqlite3` when run from the API folder. Set `FOOTBALL_DB_PATH` to override it.

## Operational readiness

Production deployment is real and verified; operational hardening is not yet fully signed off. The remaining verification work includes Cloud Run ingress and edge rate-limiting posture, least-privilege IAM, Firestore backup/PITR configuration and a restore drill, monitoring/alerting, and a documented rollback procedure. See [the live deployment and operations guide](docs/CLOUD_RUN_DEPLOYMENT.md) and [the readiness audit](docs/READINESS_AUDIT.md).

The production public-route allowlist intentionally exposes only approved read-only endpoints. Internal diagnostics must not be assumed to be publicly reachable. Verify the live service configuration before making infrastructure changes.
