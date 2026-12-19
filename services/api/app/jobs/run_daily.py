"""Scheduled ingestion, evaluation, candidate generation, and governed publication."""
from __future__ import annotations

from app.jobs.daily_pipeline import run as ingest
from app.jobs.evaluate_models import run as evaluate
from app.jobs.generate_forecasts import generate as generate_forecasts
from app.forecast_archive import initialize_archive, settled_forecast_performance
from app.publication import publish_eligible_forecasts, publication_status
from app.time_utils import forecast_calendar_date
from app.storage import connect, initialize, save_forecast_performance


def main() -> dict:
    ingestion = ingest()
    if ingestion["sources_ok"] == 0:
        raise SystemExit("Daily job stopped: no public data source could be refreshed.")
    evaluation = evaluate()
    forecasts = generate_forecasts()

    connection = connect()
    try:
        initialize(connection)
        initialize_archive(connection)
        publication = publish_eligible_forecasts(connection)
        today_status = publication_status(
            connection, forecast_date=forecast_calendar_date()
        )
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
