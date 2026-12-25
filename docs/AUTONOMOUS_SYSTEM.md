# Autonomous football forecasting system

## Product rules

- There is no administrator dashboard, manual match selection, or manual forecast publishing.
- The public site displays only forecasts produced by the independent model pipeline.
- The original internal model pipeline consumes football facts (fixtures, results and statistics), never another prediction site's tips or score predictions.
- A separately approved **Independent Prediction Boards** feature may consume exact-score predictions from three explicitly licensed APIs. Those provider predictions are stored and published in separate collections/pages, are never used as training data, and cannot influence the original internal model forecasts or publication decisions.
- Every published forecast is immutable and timestamped. Settled results are recorded separately.
- If data is stale, missing, inconsistent, or outside the model's validated competition coverage, the system publishes fewer forecasts or none. It must not invent fixtures or fill a quota with weak matches.

## Data collection without a paid football API

The first adapter reads OpenFootball public-domain (CC0) datasets from their public GitHub repositories:
- `openfootball/football.json`: JSON fixtures and results for selected major European leagues.
- `openfootball/world`: Football.TXT schedules and results, including historical Nigeria Professional Football League seasons.

The source projects explicitly describe their datasets as public domain/CC0. They are community-maintained datasets, not guaranteed live-score services. Their own documentation says update timing is not guaranteed and no real-time results service is provided. Therefore ingestion must record source URL, fetch time, checksum, row count and failures, and forecast publishing must enforce freshness checks.

Do not use football-data.co.uk's free CSV archive for automated AI training: its current fair-use notice expressly excludes commercial or AI data-training projects using automated bots/scrapers.

## Pipeline stages

1. Fetch permitted public datasets politely with timeouts and a descriptive user agent.
2. Parse and normalize match dates, teams, competitions, seasons and full-time scores.
3. Persist raw-source provenance and normalized matches in SQLite during development.
4. Build chronological team features using only matches completed before each forecast kickoff.
5. Train statistical and machine-learning candidates independently.
6. Run rolling-origin backtests and compare with simple baselines.
7. Calibrate probabilities and measure log loss, Brier score, ranked probability score and exact-score likelihood.
8. Publish at most ten fixtures only when the data and model quality gates pass.
9. Reconcile final results and evaluate each immutable forecast.
10. Retrain only on eligible historical data; promote a new model version only if out-of-sample metrics improve.

## Important coverage limits

OpenFootball is an excellent legal starting point, not a complete commercial-grade live data feed. Nigeria's repository currently provides historical seasons, while current-season schedules and results may be incomplete or delayed. The system must expose source freshness and coverage rather than silently treating an old file as current.

A fully automatic production deployment still needs a persistent hosted database and a scheduler (for example, Cloud Run Jobs + Cloud Scheduler). The local SQLite store is a development implementation, not a multi-instance production database.


## Independent model candidates (version 0.2)

The forecasting layer now emits separate Poisson and Dixon–Coles score distributions plus a separate chronological Elo 1X2 forecast. It does not blend these candidates using arbitrary weights. The current Dixon–Coles rho is a provisional parameter, not a fitted or validated league-specific estimate.

The rolling-origin evaluator reports Brier score and log loss for each candidate and compares 1X2 Brier score with a historical-frequency baseline. For each target date, all same-day and future results are excluded. Since the source data is date-only, this conservative rule also excludes matches earlier on the same calendar day.

## Model promotion governance

A candidate cannot be promoted solely because it produces predictions. The governance gate requires:
- A chronological backtest explicitly confirming same-day exclusion, with a target-date window disjoint from the later holdout.
- At least 300 evaluated matches by default (configurable).
- A Brier score improvement of at least 1% over the historical-frequency baseline.
- A valid log-loss score.

If no candidate meets all gates, no model is promoted and public forecast publishing must remain disabled. These are initial conservative gates; they should be reviewed after sufficient real historical evaluation, not relaxed to force a result.

## Running an evaluation from the locally collected database

After ingestion has populated the SQLite database, run:

```bash
python -m app.jobs.evaluate_models
```

This performs a chronological model comparison, applies conservative promotion gates, and stores the report. The public API exposes the latest result at `/api/v1/system/model-status`. Publishing remains disabled regardless of evaluation outcome until the separate publication, result-settlement and operational safety pipeline is implemented.

The candidate set also includes a dependency-free multinomial logistic-regression model trained on historical team form, goals-for/against, league scoring averages and Elo difference. Every training example is built from matches dated strictly before that example. The model requires a minimum training sample and all three outcome classes; otherwise it returns no forecast. It is evaluated separately and is not automatically blended with the scoreline models.

## Persistent production storage

SQLite remains the default for local development. The API and ingestion/evaluation jobs now also support Google Cloud Firestore when `FOOTBALL_STORAGE_BACKEND=firestore` is set. Firestore uses Application Default Credentials; do not place service-account keys in source control. See [Cloud Run deployment](CLOUD_RUN_DEPLOYMENT.md) for the intended scheduled-job architecture. Cloud resources have not been created or deployed.

For fair comparison, each candidate's Brier score is compared with a historical-frequency baseline computed on that candidate's exact evaluated fixture sample. Models that cannot forecast a fixture are not scored on it. The logistic model is retrained at the first observed fixture date of each competition/month and held fixed for that month; its feature vectors still use only results available before each individual fixture date.

## Independent chronological holdout and calibration

The evaluator now reports two separate views:
- Rolling-origin candidate comparison across the eligible historical timeline.
- A final holdout segment selected by unique match dates (default 80% earlier dates / 20% later dates). All matches on a calendar date stay together, and each holdout forecast uses only completed results strictly before its target date.

For Poisson, Dixon–Coles and Elo, the holdout report includes Brier score, log loss, 1X2 outcome accuracy, exact-score hit rate where applicable, and one-vs-rest reliability bins with expected calibration error. Calibration bins are descriptive diagnostics, not a guarantee that probabilities are calibrated.

Promotion now requires at least 300 evaluated matches in BOTH rolling and holdout samples, valid Brier/log-loss metrics, and at least 1% Brier improvement over each candidate's own matched baseline in both samples. A missing or insufficient holdout blocks promotion. Even a passing gate does not automatically enable public publishing; the API publishing flag remains hard-disabled pending a separately reviewed publication workflow.



## Fresh-source fixture gate and evidence-ranked selection

Daily candidate generation now retains source provenance when loading stored matches and checks each upcoming fixture against its own source snapshot. A fixture is eligible only when that exact source URL refreshed successfully and is within the configured freshness window (currently 72 hours). Stale or unknown-source fixtures are withheld. If no source is fresh, the generator produces no candidates. Historical completed matches remain available to training after duplicate/conflict filtering; the freshness gate is specifically applied to upcoming fixture candidates.

Eligible fixtures are ranked by the smaller of the home team's prior home-match sample and away team's prior away-match sample, then by combined team sample and competition history. All ranking samples are restricted to completed matches dated strictly before the target fixture date. The generator still caps output at ten and skips fixtures whose goal model lacks its minimum history. This is a transparent data-depth ranking, not a claim that a fixture is more likely to win or that its forecast is more accurate.

## Archived forecast performance scoring

Settled immutable forecast snapshots are evaluated against the corresponding factual
match result. The SQLite evaluator reports 1X2 multiclass Brier score, categorical
log loss, outcome accuracy, and probability reliability bins for Poisson,
Dixon–Coles, and Elo where valid probabilities were archived. For Poisson and
Dixon–Coles, it also reports exact-score hit rate and the negative log probability
assigned to the actual score when the archived score matrix contains that score.

The report identifies how many fixtures contain all three candidate families,
so family metrics can be compared on a common fixture sample where available.
It does not claim superiority from small samples and does not promote models.
Firestore cross-collection performance evaluation remains unsupported and is
reported as unavailable rather than estimated. Candidate forecasts remain
unpublished.

## Archived forecast performance and model comparison

The immutable forecast archive now stores the logistic ML candidate when sufficient
history exists, alongside Poisson, Dixon–Coles and Elo. Daily generation fits one
ML candidate per competition and reuses it across that day's fixtures. Performance
reporting separates each family's available sample from a strictly matched four-family
sample. Competition comparisons are withheld until at least 30 matched settled
snapshots exist. This is descriptive reporting, not an automatic promotion gate.

See `docs/READINESS_AUDIT.md` for the current engineering blockers and release gates.
