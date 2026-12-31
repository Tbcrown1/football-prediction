"""Generate a bounded reserve pool of evidence-ranked fresh-source candidates."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging

from app.forecast_archive import forecast_id, initialize_archive, save_forecast_snapshots
from app.forecasting import forecast_fixture
from app.models.ml_outcome import fit_model as fit_ml_model
from app.data_quality import (
    filter_fresh_source_fixtures, rank_fixtures_by_history,
    select_unique_upcoming, stale_competitions, unique_completed_history,
)
from app.models.advanced import fit_decay_dixon_coles
from app.publication import publication_settings
from app.storage import connect, initialize, load_matches, source_health
from app.time_utils import forecast_calendar_date

logger = logging.getLogger("football-forecast-generation")


def generate(*, today: str | None = None, limit: int = 200) -> dict:
    now = datetime.now(timezone.utc)
    forecast_date = today or forecast_calendar_date(now)
    connection = connect()
    try:
        initialize(connection)
        initialize_archive(connection)
        matches = load_matches(connection)
        sources = source_health(connection)
        raw_completed_history = [
            row for row in matches
            if row.get("home_goals") is not None and row.get("away_goals") is not None
        ]
        history = unique_completed_history(matches)
        history_records_excluded = len(raw_completed_history) - len(history)
        target_count = max(0, min(int(limit), 200))

        fresh_source_matches, freshness = filter_fresh_source_fixtures(matches, sources)
        upcoming, data_quality = select_unique_upcoming(
            fresh_source_matches, forecast_date=forecast_date, now=now
        )
        # Only fixtures the publisher can use, chosen by date before ranking.
        settings = publication_settings()
        last_date = (
            date.fromisoformat(forecast_date) + timedelta(days=settings["horizon_days"])
        ).isoformat()
        stale = stale_competitions(
            matches, forecast_date=forecast_date, max_lag_days=settings["max_result_lag_days"]
        )
        upcoming = [
            row for row in upcoming
            if row["match_date"] <= last_date and row["competition"] not in stale
        ]
        ranked_upcoming = rank_fixtures_by_history(upcoming, history)

        records = []
        skipped = []
        ml_models_by_competition = {}
        decay_models = {}
        for fixture in ranked_upcoming:
            if len(records) >= target_count:
                break
            competition = fixture["competition"]
            if competition not in ml_models_by_competition:
                ml_models_by_competition[competition] = fit_ml_model(history, competition)
            if competition not in decay_models:
                decay_models[competition] = fit_decay_dixon_coles(
                    history, competition, as_of=forecast_date
                )
            forecast = forecast_fixture(
                fixture, history, ml_model=ml_models_by_competition[competition],
                fit_ml=False, decay_model=decay_models[competition],
            )
            if forecast is None:
                skipped.append({
                    "match_id": fixture["match_id"],
                    "reason": "Insufficient eligible pre-match history for the goal model.",
                })
                continue
            source_url = fixture.get("source_url")
            source_checksum = fixture.get("source_checksum")
            if not source_url or not source_checksum:
                skipped.append({
                    "match_id": fixture["match_id"],
                    "reason": "Missing current source URL or checksum provenance.",
                })
                continue
            forecast["source_provenance"] = {
                "source_url": source_url,
                "source_checksum": source_checksum,
            }
            model_version = forecast["model_version"]
            record_id = forecast_id(fixture["match_id"], model_version, forecast_date)
            records.append({
                "forecast_id": record_id,
                "match_id": fixture["match_id"],
                "model_version": model_version,
                "forecast_date": forecast_date,
                "kickoff_time": fixture.get("kickoff_time"),
                "competition": fixture["competition"],
                "home_team": fixture["home_team"],
                "away_team": fixture["away_team"],
                "generated_at": now.isoformat(),
                "publication_status": "candidate",
                "forecast": forecast,
            })

        inserted = save_forecast_snapshots(connection, records)
        return {
            "forecast_date": forecast_date,
            "source_freshness_gate": freshness,
            "upcoming_fixtures_found": len(upcoming),
            "competitions_withheld_for_missing_results": sorted(stale),
            "data_quality": data_quality,
            "historical_records_excluded_from_training": history_records_excluded,
            "candidate_forecasts_generated": len(records),
            "new_snapshots_inserted": inserted,
            "skipped_for_insufficient_history": skipped,
            "selection_policy": (
                "Fresh-source fixtures within the publication window, from leagues with current results; prioritised by the smaller of the home-team home sample "
                "and away-team away sample, then combined team sample and competition history. "
                "All training results remain strictly earlier than the fixture date."
            ),
            "publication_stage": "separate_governed_stage",
            "note": (
                "Candidate snapshots are archived here. The daily runner invokes the separate "
                "governed publication stage, which publishes at most ten per match date."
            ),
        }
    finally:
        connection.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(generate())
