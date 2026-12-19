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
- Development persistence: SQLite with source provenance and checksums.
- Production runtime: Cloud Run API and daily job, Cloud Scheduler, and the configured hosted database.

## Data-source policy

The initial adapter uses OpenFootball datasets released under CC0/public-domain terms:
- `openfootball/football.json` for JSON fixtures and results in selected major European leagues.
- `openfootball/world` for Football.TXT datasets, including historical Nigerian league seasons.

The source repositories are community-maintained, not guaranteed live-score services. The system records the time and checksum of successful source fetches and checks fixture provenance against the latest successful snapshot. This measures our fetch recency, not necessarily the underlying dataset's update time; source-level update timestamps and competition completeness are not independently guaranteed. The system must withhold forecasts when evidence is stale, missing or ambiguous. The free Football-Data.co.uk CSV archive is intentionally excluded from automated AI training because its published fair-use notice disallows commercial/AI training projects using automated bots or scrapers.

## Repository status

The `main` branch contains ingestion, SQLite/Firestore storage adapters, four candidate model families, chronological rolling and holdout evaluation, immutable forecast archiving, trusted result reconciliation, governed append-only publication, API security controls and CI/emulator tests. The API is deployed on Cloud Run in `africa-south1`, the daily pipeline runs as a Cloud Run Job, and the public website is hosted on Firebase Hosting. Production publication is limited to forecasts that pass model, freshness, fixture-date, probability and team-conflict gates. The daily publisher targets up to 10 fixtures; it cannot guarantee 10 when the factual source data does not contain at least 10 eligible matches.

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

## Production prerequisites

Production services are deployed, but deployment does not prove operational completeness. Continue validating persistent storage, IAM, monitoring, backups and restore, source freshness and rollback. Public community datasets do not guarantee complete current fixtures, live scores, injuries, lineups or player availability. Where verified facts are unavailable, the platform must state the limitation and withhold a forecast rather than invent data.

## Model comparison and governance

The forecasting engine now evaluates separate Poisson, Dixon–Coles and Elo candidates. Rolling-origin evaluation excludes all same-day and future results for each target date and reports Brier score and log loss against a historical-frequency baseline.

Candidate promotion is deliberately conservative: separate chronological rolling and walk-forward holdout windows must each contain at least 300 evaluated matches and 30 distinct dates, improve Brier score over the matched baseline by at least 1%, and avoid worse log loss. Publication separately checks evaluation recency, source freshness, future fixture dates, valid promoted-model probabilities and fixture identity. The current Dixon–Coles correction parameter is provisional and has not been fitted per league.

## Running an evaluation from the locally collected database

After ingestion has populated the SQLite database, run:

```bash
python -m app.jobs.evaluate_models
```

This performs chronological rolling and walk-forward holdout evaluation, applies conservative promotion gates, and stores the report. The daily runner then generates a reserve pool of candidates and invokes the separate governed publication stage. Model eligibility alone never bypasses publication checks.

The candidate set also includes a dependency-free multinomial logistic-regression model trained on historical team form, goals-for/against, league scoring averages and Elo difference. Every training example is built from matches dated strictly before that example. The model requires a minimum training sample and all three outcome classes; otherwise it returns no forecast. It is evaluated separately and is not automatically blended with the scoreline models.

## Persistent production storage

SQLite remains the default for local development. The API and ingestion/evaluation jobs now also support Google Cloud Firestore when `FOOTBALL_STORAGE_BACKEND=firestore` is set. Firestore uses Application Default Credentials; do not place service-account keys in source control. See [Cloud Run deployment](docs/CLOUD_RUN_DEPLOYMENT.md) for the intended scheduled-job architecture. Cloud Run, Cloud Scheduler and Firebase Hosting are deployed for the current production environment; verify live configuration before changing infrastructure.

## Scheduled operation

The API Docker image supports a persistent Firestore backend for Cloud Run. The daily Cloud Run Job entry point `python -m app.jobs.run_daily` runs ingestion, model evaluation, candidate generation, governed publication and performance materialization. Cloud Scheduler triggers the daily job at midnight Africa/Lagos time; forecast dates and the public board use Nigeria local calendar dates (WAT, UTC+1). See [the deployment guide](docs/CLOUD_RUN_DEPLOYMENT.md).

The public dashboard displays data-source freshness, model-evaluation status, today's published forecast count and settled performance. It does not expose administrative controls or manual prediction editing.

## Independent holdout validation and calibration

Model evaluation now uses disjoint target-date windows: rolling-origin comparison is restricted to the earlier dates, and a later walk-forward holdout is selected by unique match dates. The two target windows cannot overlap; matches on the same date remain in one segment, and every forecast uses only results strictly before its target date. Earlier holdout results may enter later holdout histories to simulate daily retraining. Holdout reports include Brier score, log loss, 1X2 accuracy, exact-score hit rate where applicable, and probability reliability bins / expected calibration error.

Promotion requires explicitly separate rolling and holdout date windows, at least 30 distinct target dates and 300 evaluated matches in each window, at least 1% Brier improvement over the candidate's own matched baseline in both samples, and no worse log loss than the matched baseline in either window. Missing or weak holdout evidence blocks promotion. Passing these evaluation gates is necessary but not sufficient for publication; the separate publication stage applies additional freshness, date, probability and fixture-integrity checks. No real-world model performance claim is made until archived forecasts settle against trusted results.



## Historical data-quality reporting

The read-only API endpoint `/api/v1/system/data-quality` reports stored fixture counts, usable unique completed matches, duplicate fixture groups, conflicting results, invalid identities/scores and team coverage by competition. Exact duplicate completed records are collapsed for model history; ambiguous or conflicting groups are excluded. This report is a coverage diagnostic, not proof that a league's source data is complete. The existing `/api/v1/system/data-health` endpoint separately reports source freshness. Publication remains conditional on the separate governance and fixture checks.


## Daily fixture freshness and ranking safeguards

Candidate generation now checks the provenance URL of every upcoming fixture against its source snapshot. Only fixtures from sources that refreshed successfully within the 72-hour freshness window are considered; stale or unknown-source fixtures are withheld, and no fresh source means no candidate forecasts. Eligible fixtures are prioritised by pre-match home/away team sample depth and competition history. The selector generates a bounded reserve pool (50 by default, hard-capped at 100) and skips fixtures that do not meet the model's historical sample requirements. The publication stage selects at most ten safe fixtures from that pool. This ranking measures available data depth, not predicted certainty or proven accuracy.

## Archived forecast scoring

When archived candidate fixtures receive factual final scores, the performance evaluator reports per-family 1X2 Brier score, log loss, outcome accuracy and reliability bins for Poisson, Dixon–Coles, Elo and logistic ML where valid probabilities exist. It also reports exact-score hit rate and actual-score probability for score-matrix models. Settlement uses only unique trusted results from source observations; conflicting and possible rescheduled results are excluded. SQLite and Firestore use the same evaluator, and the daily job stores a materialized performance snapshot for the public read-only endpoint. These metrics are descriptive only: small samples do not establish superiority, and the evaluator never enables publishing. Firestore storage integration and browser Security Rules have been tested against the local Firestore Emulator and in CI. This is not a substitute for a separately provisioned staging Firestore project, production IAM verification or cloud deployment.

## Run a real-data model audit

A manually triggered GitHub Actions workflow, **Historical Model Audit**, downloads the configured public OpenFootball datasets, runs ingestion, model evaluation and unpublished candidate generation against an ephemeral SQLite database, and uploads a JSON report artifact. It does not enable publishing or deploy anything.

To run it, open **Actions → Historical Model Audit → Run workflow**, select `autonomous-ai-pipeline`, and start the run. When it finishes, download the `historical-model-audit` artifact and inspect source coverage, rolling/holdout windows, model metrics and promotion eligibility. The report artifact is retained for 14 days; no local database is committed.

## Archived forecast evaluation and release readiness

Settled candidate snapshots are evaluated with per-family 1X2 Brier score, log loss,
outcome accuracy and calibration bins. Poisson and Dixon–Coles additionally receive
exact-score and actual-score probability metrics. Logistic ML is archived when it has
enough training history. Direct family comparisons use only snapshots containing
valid probabilities for every candidate family. Competition-level comparisons are
withheld until at least 30 matched snapshots exist. These descriptive reports never
promote a model or enable publication.

See [the engineering readiness audit](docs/READINESS_AUDIT.md) for known limitations,
release gates and the deployment path. The project remains pre-production: live
Firestore integration, cloud infrastructure, a completed restore drill and
real-world predictive accuracy have not yet been validated.
