"""Scheduled ingestion, evaluation, candidate generation, and governed publication."""
from __future__ import annotations

import logging
import os

from app.independent_predictions.high_confidence_pipeline import run as run_high_confidence
from app.jobs.daily_pipeline import run as ingest
from app.jobs.evaluate_models import run as evaluate
from app.jobs.generate_forecasts import generate as generate_forecasts
from app.forecast_archive import initialize_archive, settled_forecast_performance
from app.publication import publish_eligible_forecasts, publication_status
from app.time_utils import forecast_calendar_date
from app.storage import connect, initialize, save_forecast_performance

logger = logging.getLogger("football-forecast-generation")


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

        # The optional board is strictly isolated and disabled by default.
        # Its failures are recorded but cannot fail or roll back the core publication.
        high_confidence = {"enabled": False, "reason": "HIGH_CONFIDENCE_ENABLED is not true."}
        if os.getenv("HIGH_CONFIDENCE_ENABLED", "false").strip().casefold() == "true":
            try:
                high_confidence = run_high_confidence(
                    connection, forecast_date=forecast_calendar_date()
                )
            except Exception as exc:
                logger.exception("Independent high-confidence pipeline failed.")
                high_confidence = {
                    "enabled": True,
                    "completed": False,
                    "error": str(exc),
                }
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
        "high_confidence": high_confidence,
    }


if __name__ == "__main__":
    print(main())
