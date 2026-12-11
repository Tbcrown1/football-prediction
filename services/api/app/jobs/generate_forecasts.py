"""Generate and archive up to ten upcoming fixture forecasts as unpublished candidates."""
from __future__ import annotations

from datetime import datetime, timezone
import logging

from app.forecast_archive import forecast_id, initialize_archive, save_forecast_snapshots
from app.forecasting import forecast_fixture
from app.storage import connect, initialize, load_matches

logger = logging.getLogger("football-forecast-generation")


def generate(*, today: str | None = None, limit: int = 10) -> dict:
    now = datetime.now(timezone.utc)
    forecast_date = today or now.date().isoformat()
    connection = connect()
    try:
        initialize(connection)
        initialize_archive(connection)
        matches = load_matches(connection)
        history = [
            row for row in matches
            if row.get("home_goals") is not None and row.get("away_goals") is not None
        ]
        upcoming = [
            row for row in matches
            if row.get("match_date") and row["match_date"] > forecast_date
            and row.get("home_goals") is None and row.get("away_goals") is None
            and row.get("match_id") and row.get("home_team") and row.get("away_team")
        ]
        upcoming.sort(key=lambda row: (
            row.get("match_date", ""),
            row.get("kickoff_time") or "99:99",
            row.get("competition", ""),
            row.get("home_team", ""),
            row.get("away_team", ""),
        ))

        records = []
        skipped = []
        for fixture in upcoming:
            forecast = forecast_fixture(fixture, history)
            if forecast is None:
                skipped.append({
                    "match_id": fixture["match_id"],
                    "reason": "Insufficient eligible pre-match history for the goal model.",
                })
                continue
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
            if len(records) >= max(1, min(limit, 10)):
                break

        inserted = save_forecast_snapshots(connection, records)
        return {
            "forecast_date": forecast_date,
            "upcoming_fixtures_found": len(upcoming),
            "candidate_forecasts_generated": len(records),
            "new_snapshots_inserted": inserted,
            "skipped_for_insufficient_history": skipped,
            "publication_enabled": False,
            "note": "Candidate snapshots are archived but are not publicly published.",
        }
    finally:
        connection.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(generate())
