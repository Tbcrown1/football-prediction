"""Daily orchestration for the isolated high-confidence 1X2 board."""
from __future__ import annotations

from datetime import datetime, timezone

from app.data_quality import unique_completed_history
from app.forecast_archive import list_forecast_snapshots
from app.independent_predictions.high_confidence import build_high_confidence_candidates
from app.independent_predictions.high_confidence_store import (
    initialize_high_confidence_store,
    save_high_confidence_publications,
    settle_high_confidence_publications,
)
from app.storage import load_matches, latest_model_evaluation, source_health


def run(connection, *, forecast_date: str, now: datetime | None = None) -> dict:
    """Generate, append and settle high-confidence selections without core mutations."""
    initialize_high_confidence_store(connection)
    current = now or datetime.now(timezone.utc)
    evaluation = latest_model_evaluation(connection)
    sources = source_health(connection)
    snapshots = list_forecast_snapshots(connection, limit=500)
    candidates = build_high_confidence_candidates(
        snapshots,
        evaluation or {},
        sources,
        forecast_date=forecast_date,
        now=current,
    )
    inserted = save_high_confidence_publications(connection, candidates)
    trusted_results = unique_completed_history(load_matches(connection))
    settled = settle_high_confidence_publications(
        connection, trusted_results, now=current
    )
    return {
        "enabled": True,
        "forecast_date": forecast_date,
        "candidate_count": len(candidates),
        "newly_published_count": inserted,
        "newly_settled_count": settled,
        "note": (
            "Separate 1X2 selection board. Only market-specific rolling and holdout "
            "evidence-qualified selections are published; no core forecast records are changed."
        ),
    }
