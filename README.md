# Football Prediction AI

An autonomous football forecasting platform. It collects permitted public football facts, builds its own match database, evaluates independent statistical and machine-learning models, and publishes only forecasts that pass data-quality and model-validation gates.

## Product scope

- Autonomous collection of public fixtures and historical results.
- Independent match modelling; no copied predictions, tips or scorelines from rival prediction websites.
- Up to 10 daily governed forecasts from a larger reserve candidate pool; fewer when fewer than 10 fixtures pass every evidence and integrity check.
- 1X2 probabilities, expected goals, scoreline distributions, goal totals and BTTS.
- Immutable forecast history and separate actual-result reconciliation.
- Chronological backtesting, calibration, model versioning and public performance reporting.
- No administrator dashboard, manual match selection or manual forecast publishing.

## Architecture

- `apps/web`: React + TypeScript + Vite public website.
- `services/api`: Python + FastAPI, ingestion, storage and forecasting services.
- `services/api/app/ingestion`: adapters for permitted public factual football datasets.
- `services/api/app/models`: independent statistical model primitives.
- `services/api/app/models/advanced.py`: time-decay Dixon–Coles and goal-margin Elo.
- Development persistence: SQLite with source provenance and checksums.
- Production runtime: Cloud Run API and daily job, Cloud Scheduler, and the configured hosted database.

## Data-source policy

The initial adapter uses OpenFootball datasets released under CC0/public-domain terms:
- `openfootball/football.json` for JSON fixtures and results in selected major European leagues.
- `openfootball/world` for Football.TXT datasets, including historical Nigerian league seasons.

The source repositories are community-maintained, not guaranteed live-score services. The system records the time and checksum of successful source fetches and checks fixture provenance against the latest successful snapshot. This measures our fetch recency, not necessarily the underlying dataset's update time; source-level update timestamps and competition completeness are not independently guaranteed. The system must withhold forecasts when evidence is stale, missing or ambiguous. The free Football-Data.co.uk CSV archive is intentionally excluded from automated AI training because its published fair-use notice disallows commercial/AI training projects using automated bots or scrapers.

## Repository status

The `main` branch contains ingestion, SQLite/Firestore storage, seven candidate methods (Poisson, Dixon–Coles, time-decay Dixon–Coles, Elo, goal-margin Elo, logistic ML, ensemble), chronological evaluation, an immutable forecast archive and governed publication. Deployment: [docs/DEPLOY.md](docs/DEPLOY.md).

Never present demo forecasts as proven performance or guaranteed outcomes.

## Development

### Web
```bash
cd apps/web
npm install
npm run dev
```

### API and ingestion
```bash
cd services/api
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Run the local public-data ingestion job:
```bash
cd services/api
python -m app.jobs.daily_pipeline
```

The local database defaults to `services/api/data/football.sqlite3` when run from the API folder. Set `FOOTBALL_DB_PATH` to override it.

Run tests:
```bash
cd services/api
PYTHONPATH=. python -m unittest discover -s tests -v
```

## Model governance

Every method is tested on the same matches in date order, using only results from before each match. It needs at least 300 matches over 30 dates in both a rolling window and a later holdout window, a Brier score at least 1% better than the historical-frequency baseline, and no worse log loss. The eligible method with the lowest holdout Brier score publishes.

Publication also requires fresh sources, complete recent results, a future kickoff within two days, and a top probability of at least 50%. At most ten forecasts are published per match date.

## Running an evaluation from the locally collected database

After ingestion has populated the SQLite database, run:

```bash
python -m app.jobs.evaluate_models
```

This performs chronological rolling and walk-forward holdout evaluation, applies conservative promotion gates, and stores the report. The daily runner then generates a reserve pool of candidates and invokes the separate governed publication stage. Model eligibility alone never bypasses publication checks.

The candidate set also includes a dependency-free multinomial logistic-regression model trained on historical team form, goals-for/against, league scoring averages and Elo difference. Every training example is built from matches dated strictly before that example. The model requires a minimum training sample and all three outcome classes; otherwise it returns no forecast. It is evaluated separately and is not automatically blended with the scoreline models.

## Storage and schedule

SQLite is the local default. Production uses Firestore (`FOOTBALL_STORAGE_BACKEND=firestore`) with Application Default Credentials. The daily job ingests, evaluates (reusing an evaluation less than 20 hours old), generates candidates, publishes and measures settled forecasts.

## Independent holdout validation and calibration

Model evaluation now uses disjoint target-date windows: rolling-origin comparison is restricted to the earlier dates, and a later walk-forward holdout is selected by unique match dates. The two target windows cannot overlap; matches on the same date remain in one segment, and every forecast uses only results strictly before its target date. Earlier holdout results may enter later holdout histories to simulate daily retraining. Holdout reports include Brier score, log loss, 1X2 accuracy, exact-score hit rate where applicable, and probability reliability bins / expected calibration error.

Promotion requires explicitly separate rolling and holdout date windows, at least 30 distinct target dates and 300 evaluated matches in each window, at least 1% Brier improvement over the candidate's own matched baseline in both samples, and no worse log loss than the matched baseline in either window. Missing or weak holdout evidence blocks promotion. Passing these evaluation gates is necessary but not sufficient for publication; the separate publication stage applies additional freshness, date, probability and fixture-integrity checks. No real-world model performance claim is made until archived forecasts settle against trusted results.



## Historical data-quality reporting

The read-only API endpoint `/api/v1/system/data-quality` reports stored fixture counts, usable unique completed matches, duplicate fixture groups, conflicting results, invalid identities/scores and team coverage by competition. Exact duplicate completed records are collapsed for model history; ambiguous or conflicting groups are excluded. This report is a coverage diagnostic, not proof that a league's source data is complete. The existing `/api/v1/system/data-health` endpoint separately reports source freshness. Publication remains conditional on the separate governance and fixture checks.


## Archived forecast scoring

When archived candidate fixtures receive factual final scores, the performance evaluator reports per-family 1X2 Brier score, log loss, outcome accuracy and reliability bins for Poisson, Dixon–Coles, Elo and logistic ML where valid probabilities exist. It also reports exact-score hit rate and actual-score probability for score-matrix models. Settlement uses only unique trusted results from source observations; conflicting and possible rescheduled results are excluded. SQLite and Firestore use the same evaluator, and the daily job stores a materialized performance snapshot for the public read-only endpoint. These metrics are descriptive only: small samples do not establish superiority, and the evaluator never enables publishing. Firestore storage integration and browser Security Rules have been tested against the local Firestore Emulator and in CI. This is not a substitute for a separately provisioned staging Firestore project, production IAM verification or cloud deployment.

## Run a real-data model audit

A manually triggered GitHub Actions workflow, **Historical Model Audit**, downloads the configured public OpenFootball datasets, runs ingestion, model evaluation and unpublished candidate generation against an ephemeral SQLite database, and uploads a JSON report artifact. It does not enable publishing or deploy anything.

To run it, open **Actions → Historical Model Audit → Run workflow**, select `main`, and start the run. When it finishes, download the `historical-model-audit` artifact and inspect source coverage, rolling/holdout windows, model metrics and promotion eligibility. The report artifact is retained for 14 days; no local database is committed.
