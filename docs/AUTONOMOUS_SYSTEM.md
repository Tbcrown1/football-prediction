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

1. Fetch the permitted datasets (and the optional football-data.org feed), recording source, time, checksum and row count.
2. Normalise teams, competitions, dates and scores; drop conflicting duplicates.
3. Back-test every method using only results from before each match.
4. Promote the eligible method with the lowest holdout Brier score.
5. Withhold leagues whose recent results are missing, then rank upcoming fixtures.
6. Publish at most ten forecasts per match date; never replace a published one.
7. Score archived forecasts against final results.

Gates and settings: see [the README](../README.md) and [the deploy guide](DEPLOY.md).

## Coverage limits

OpenFootball is community-maintained and can lag by weeks. The football-data.org feed covers the eight European leagues but not Nigeria. A league without current results is not published.
