"""Scheduled daily ingestion, evaluation, and unpublished forecast generation."""
from __future__ import annotations

from app.jobs.daily_pipeline import run as ingest
from app.jobs.evaluate_models import run as evaluate
from app.jobs.generate_forecasts import generate as generate_forecasts


def main() -> dict:
    ingestion = ingest()
    if ingestion["sources_ok"] == 0:
        raise SystemExit("Daily job stopped: no public data source could be refreshed.")
    evaluation = evaluate()
    forecasts = generate_forecasts()
    return {
        "ingestion": ingestion,
        "evaluation": evaluation,
        "forecast_generation": forecasts,
        "publishing_enabled": False,
    }


if __name__ == "__main__":
    print(main())
