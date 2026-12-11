# Autonomous football forecasting system

## Product rules

- There is no administrator dashboard, manual match selection, or manual forecast publishing.
- The public site displays only forecasts produced by the independent model pipeline.
- The model consumes football facts (fixtures, results and statistics), never another prediction site's tips or score predictions.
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
