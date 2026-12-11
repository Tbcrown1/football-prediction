"""Single entry point for a scheduled Cloud Run Job.

The job ingests permitted factual football datasets, then evaluates candidate
models against the persistent historical database. Forecast publishing remains
disabled until a separate validated publishing workflow is implemented.
"""
from __future__ import annotations

from app.jobs.daily_pipeline import run as ingest
from app.jobs.evaluate_models import run as evaluate


def main() -> dict:
    ingestion = ingest()
    if ingestion["sources_ok"] == 0:
        raise SystemExit("Daily job stopped: no public data source could be refreshed.")
    evaluation = evaluate()
    return {
        "ingestion": ingestion,
        "evaluation": evaluation,
        "publishing_enabled": False,
    }


if __name__ == "__main__":
    print(main())
