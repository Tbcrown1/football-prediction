"""Scheduled ingestion, evaluation, candidate generation, and governed publication."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.jobs.daily_pipeline import run as ingest
from app.jobs.evaluate_models import run as evaluate
from app.jobs.generate_forecasts import generate as generate_forecasts
from app.forecast_archive import initialize_archive, settled_forecast_performance
from app.publication import publish_eligible_forecasts, publication_status
from app.time_utils import forecast_calendar_date
from app.storage import connect, initialize, latest_model_evaluation, save_forecast_performance
from app.forecasting import MODEL_VERSION

EVALUATION_REUSE_HOURS = 20


def _recent_evaluation() -> dict | None:
    """Today's evaluation, if it was produced by the current model set."""
    connection = connect()
    try:
        initialize(connection)
        latest = latest_model_evaluation(connection)
    finally:
        connection.close()
    if not latest or latest["report"].get("candidate_set") != MODEL_VERSION:
        return None
    evaluated_at = datetime.fromisoformat(latest["evaluated_at"])
    if evaluated_at.tzinfo is None:
        evaluated_at = evaluated_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - evaluated_at > timedelta(hours=EVALUATION_REUSE_HOURS):
        return None
    return latest


def main() -> dict:
    ingestion = ingest()
    if ingestion["sources_ok"] == 0:
        raise SystemExit("Daily job stopped: no public data source could be refreshed.")
    cached = _recent_evaluation()
    evaluation = (
        {"reused": True, "evaluated_at": cached["evaluated_at"], "governance": cached["governance"]}
        if cached else evaluate()
    )
    forecasts = generate_forecasts()

    connection = connect()
    try:
        initialize(connection)
        initialize_archive(connection)
        publication = publish_eligible_forecasts(connection)
        today_status = publication_status(
            connection, forecast_date=forecast_calendar_date()
        )
        performance = None
        if not cached:  # once a day is enough for settled results
            performance = settled_forecast_performance(connection)
            save_forecast_performance(connection, performance)
    finally:
        connection.close()

    return {
        "ingestion": ingestion,
        "evaluation": evaluation,
        "forecast_generation": forecasts,
        "forecast_performance": performance,
        "publication": publication,
        "published_today": today_status["published"],
        "published_count_today": today_status["published_count"],
    }


if __name__ == "__main__":
    print(main())
