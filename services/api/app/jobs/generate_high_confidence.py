"""Separate high-confidence candidate generation; never publishes to the original board."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any, Callable, Iterable, Mapping

from app.data_quality import (
    filter_fresh_source_fixtures,
    rank_fixtures_by_history,
    select_unique_upcoming,
    unique_completed_history,
)
from app.forecast_archive import initialize_archive
from app.forecasting import forecast_fixture
from app.independent_predictions import (
    build_high_confidence_calibration,
    extract_holdout_high_confidence_calibration,
    evaluate_high_confidence_candidate,
)
from app.independent_storage import initialize_independent_storage, save_high_confidence_snapshot
from app.models.ml_outcome import fit_model as fit_ml_model
from app.storage import connect, initialize, load_matches, source_health, latest_model_evaluation
from app.time_utils import forecast_calendar_date

MAX_ARCHIVE_CALIBRATION_RECORDS = 10000


def _load_calibration_archive(connection, limit: int = MAX_ARCHIVE_CALIBRATION_RECORDS) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), MAX_ARCHIVE_CALIBRATION_RECORDS))
    if isinstance(connection, sqlite3.Connection):
        rows = connection.execute(
            "SELECT match_id, generated_at, forecast_json FROM forecast_archive ORDER BY generated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        result = []
        for row in rows:
            try:
                forecast = json.loads(row["forecast_json"])
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            result.append({"match_id": row["match_id"], "generated_at": row["generated_at"], "forecast": forecast})
        return result

    from google.cloud import firestore
    query = (
        connection.collection("forecast_archive")
        .order_by("generated_at", direction=firestore.Query.DESCENDING)
        .limit(limit)
    )
    return [
        {"match_id": row.get("match_id"), "generated_at": row.get("generated_at"), "forecast": row.get("forecast", {})}
        for document in query.stream()
        if isinstance((row := document.to_dict() or {}).get("forecast"), dict)
    ]


def generate_candidates(
    fixtures: Iterable[Mapping[str, Any]],
    history: Iterable[Mapping[str, Any]],
    calibration_archive: Iterable[Mapping[str, Any]],
    actual_results: Mapping[str, Mapping[str, Any]],
    *,
    now: datetime,
    limit: int = 100,
    forecast_function: Callable[..., dict[str, Any] | None] = forecast_fixture,
    model_fitter: Callable[..., dict[str, Any] | None] = fit_ml_model,
    calibration_evidence: Mapping[str, Mapping[str, Mapping[str, Any]]] | None = None,
    calibration_source: str = "settled_forecast_archive",
    calibration_evaluated_at: str | None = None,
) -> dict[str, Any]:
    """Generate separate 1X2 high-confidence snapshots from future fixtures."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    now = now.astimezone(timezone.utc)
    history_rows = list(history)
    calibration = dict(calibration_evidence) if calibration_evidence else build_high_confidence_calibration(calibration_archive, actual_results)
    target_limit = max(0, min(int(limit), 100))
    models_by_competition: dict[str, dict[str, Any] | None] = {}
    snapshots: list[dict[str, Any]] = []
    withheld: dict[str, int] = {}
    evaluated = 0

    for fixture in fixtures:
        if len(snapshots) >= target_limit:
            break
        competition = fixture.get("competition")
        if not competition:
            withheld["missing_competition"] = withheld.get("missing_competition", 0) + 1
            continue
        if competition not in models_by_competition:
            models_by_competition[competition] = model_fitter(history_rows, competition)
        forecast = forecast_function(
            fixture, history_rows, ml_model=models_by_competition[competition], fit_ml=False,
        )
        if not isinstance(forecast, dict):
            withheld["insufficient_model_history"] = withheld.get("insufficient_model_history", 0) + 1
            continue
        model_probabilities = {
            name: {
                "home": model.get("home_win"),
                "draw": model.get("draw"),
                "away": model.get("away_win"),
            }
            for name in ("poisson", "dixon_coles", "elo", "ml_logistic")
            if isinstance((model := forecast.get(name)), Mapping)
        }
        decision = evaluate_high_confidence_candidate(model_probabilities, calibration)
        evaluated += 1
        if not decision.publishable:
            reason = decision.reason
            withheld[reason] = withheld.get(reason, 0) + 1
            continue

        underlying_version = str(forecast.get("model_version") or "unknown")
        snapshot_version = "high-confidence-1x2-v1:" + underlying_version
        evidence = calibration.get(decision.selection or "", {})
        snapshots.append({
            "match_id": str(fixture.get("match_id") or forecast.get("fixture_id") or ""),
            "model_version": snapshot_version,
            "underlying_model_version": underlying_version,
            "match_date": str(fixture.get("match_date") or ""),
            "created_at": now.isoformat(),
            "competition": competition,
            "home_team": fixture.get("home_team"),
            "away_team": fixture.get("away_team"),
            "kickoff_time": fixture.get("kickoff_time"),
            "fixture_source_url": fixture.get("source_url"),
            "fixture_source_checksum": fixture.get("source_checksum"),
            "model_probabilities": model_probabilities,
            "market": decision.market,
            "selection": decision.selection,
            "probability": decision.probability,
            "agreeing_models": list(decision.agreeing_models),
            "calibration_evidence": {
                model: evidence[model] for model in decision.agreeing_models if model in evidence
            },
            "calibration_source": calibration_source,
            "calibration_evaluated_at": calibration_evaluated_at,
            "decision_reason": decision.reason,
        })

    return {
        "evaluated_candidates": evaluated,
        "publishable_candidates": len(snapshots),
        "withheld_reasons": withheld,
        "snapshots": snapshots,
        "calibration_model_count": sum(len(models) for models in calibration.values()),
        "calibration_note": "Calibration uses only settled archived forecasts matched to trusted completed results.",
    }


def run(*, forecast_date: str | None = None, limit: int = 100) -> dict[str, Any]:
    import os
    if os.getenv("INDEPENDENT_BOARDS_ENABLED", "false").strip().lower() != "true":
        return {"enabled": False, "message": "Independent boards are disabled; no fixtures were evaluated or written."}
    now = datetime.now(timezone.utc)
    target_date = forecast_date or forecast_calendar_date(now)
    connection = connect()
    try:
        initialize(connection)
        initialize_archive(connection)
        initialize_independent_storage(connection)
        matches = load_matches(connection)
        history = unique_completed_history(matches)
        sources = source_health(connection)
        fresh_matches, freshness = filter_fresh_source_fixtures(matches, sources)
        fixtures, data_quality = select_unique_upcoming(fresh_matches, forecast_date=target_date)
        ranked = rank_fixtures_by_history(fixtures, history)
        evaluation = latest_model_evaluation(connection)
        calibration_evidence = {}
        calibration_source = "settled_forecast_archive"
        calibration_evaluated_at = None
        if evaluation and isinstance(evaluation.get("report"), dict):
            evaluated_at = evaluation.get("evaluated_at")
            try:
                evaluated_timestamp = datetime.fromisoformat(str(evaluated_at).replace("Z", "+00:00"))
                if evaluated_timestamp.tzinfo is not None and 0 <= (now - evaluated_timestamp.astimezone(timezone.utc)).total_seconds() <= 72 * 3600:
                    holdout = evaluation["report"].get("holdout_validation")
                    if isinstance(holdout, dict):
                        calibration_evidence = extract_holdout_high_confidence_calibration(holdout)
                        if calibration_evidence:
                            calibration_source = "chronological_holdout"
                            calibration_evaluated_at = str(evaluated_at)
            except (TypeError, ValueError):
                calibration_evidence = {}
        calibration_archive = [] if calibration_evidence else _load_calibration_archive(connection)
        actual_results = {
            str(row["match_id"]): {
                "home_goals": int(row["home_goals"]),
                "away_goals": int(row["away_goals"]),
            }
            for row in history
            if row.get("match_id") and row.get("home_goals") is not None and row.get("away_goals") is not None
        }
        report = generate_candidates(
            ranked, history, calibration_archive, actual_results, now=now, limit=limit,
            calibration_evidence=calibration_evidence or None,
            calibration_source=calibration_source,
            calibration_evaluated_at=calibration_evaluated_at,
        )
        snapshots = report.pop("snapshots")
        dry_run = os.getenv("INDEPENDENT_BOARDS_DRY_RUN", "false").strip().lower() == "true"
        inserted = 0 if dry_run else sum(
            int(save_high_confidence_snapshot(connection, snapshot))
            for snapshot in snapshots
        )
        return {
            "forecast_date": target_date,
            "source_freshness": freshness,
            "fixture_data_quality": data_quality,
            **report,
            "new_snapshots_inserted": inserted,
            "would_insert_in_dry_run": len(snapshots) if dry_run else None,
            "dry_run": dry_run,
            "publication_stage": "separate_high_confidence_archive",
            "note": "No candidate is published without independent model consensus and per-model settled calibration evidence.",
        }
    finally:
        connection.close()


if __name__ == "__main__":
    print(run())
