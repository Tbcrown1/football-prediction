"""Immutable forecast snapshots, separate from mutable factual match results."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from math import isfinite, log
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.forecasting import MODEL_FAMILIES, SCORE_FAMILIES
from app.time_utils import forecast_calendar_date


def forecast_id(match_id: str, model_version: str, forecast_date: str) -> str:
    """One immutable snapshot per fixture/model version/Nigeria forecast calendar date."""
    raw = f"{match_id}|{model_version}|{forecast_date}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def initialize_archive(connection) -> None:
    if not isinstance(connection, sqlite3.Connection):
        return
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS forecast_archive (
            forecast_id TEXT PRIMARY KEY,
            match_id TEXT NOT NULL,
            model_version TEXT NOT NULL,
            forecast_date TEXT NOT NULL,
            kickoff_time TEXT,
            competition TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            publication_status TEXT NOT NULL DEFAULT 'candidate',
            forecast_json TEXT NOT NULL,
            UNIQUE(match_id, model_version, forecast_date)
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_forecast_archive_date "
        "ON forecast_archive(forecast_date, competition)"
    )
    connection.commit()


def save_forecast_snapshots(connection, records: list[dict[str, Any]]) -> int:
    """Insert snapshots once. Re-running a daily job never overwrites a forecast."""
    if not records:
        return 0

    # Apply identical validation before either backend writes a snapshot.
    for record in records:
        expected_id = forecast_id(
            record["match_id"],
            record["model_version"],
            record["forecast_date"],
        )
        if record.get("forecast_id") != expected_id:
            raise ValueError("forecast_id does not match its fixture/model/date identity.")
        if not isinstance(record.get("forecast"), dict):
            raise ValueError("A forecast snapshot must contain a forecast object.")
        json.dumps(
            record["forecast"],
            separators=(",", ":"),
            allow_nan=False,
        )

    if not isinstance(connection, sqlite3.Connection):
        from google.api_core.exceptions import AlreadyExists
        collection = connection.collection("forecast_archive")
        inserted = 0
        for record in records:
            document = collection.document(record["forecast_id"])
            try:
                document.create(record)
                inserted += 1
            except AlreadyExists:
                # Existing snapshots are intentionally immutable.
                continue
        return inserted

    inserted = 0
    for record in records:
        payload = json.dumps(record["forecast"], separators=(",", ":"), allow_nan=False)
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO forecast_archive(
                forecast_id, match_id, model_version, forecast_date, kickoff_time,
                competition, home_team, away_team, generated_at,
                publication_status, forecast_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'candidate', ?)
            """,
            (
                record["forecast_id"], record["match_id"], record["model_version"],
                record["forecast_date"], record.get("kickoff_time"),
                record["competition"], record["home_team"], record["away_team"],
                record["generated_at"], payload,
            ),
        )
        inserted += cursor.rowcount
    connection.commit()
    return inserted


def list_forecast_snapshots(connection, *, limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 500))
    if not isinstance(connection, sqlite3.Connection):
        query = (
            connection.collection("forecast_archive")
            .order_by("generated_at", direction="DESCENDING")
            .limit(limit)
        )
        rows = []
        for document in query.stream():
            row = document.to_dict()
            row["forecast_id"] = document.id
            rows.append(row)
        return rows

    rows = connection.execute(
        """
        SELECT forecast_id, match_id, model_version, forecast_date, kickoff_time,
               competition, home_team, away_team, generated_at,
               publication_status, forecast_json
        FROM forecast_archive
        ORDER BY generated_at DESC, competition, home_team
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["forecast"] = json.loads(item.pop("forecast_json"))
        result.append(item)
    return result


def list_forecast_snapshots_for_date(connection, forecast_date: str) -> list[dict[str, Any]]:
    """All candidates for one forecast date, newest first; bounded reads."""
    if not isinstance(connection, sqlite3.Connection):
        rows = []
        for document in connection.collection("forecast_archive").where(
            "forecast_date", "==", forecast_date
        ).stream():
            row = document.to_dict()
            row["forecast_id"] = document.id
            rows.append(row)
        return sorted(rows, key=lambda r: str(r.get("generated_at")), reverse=True)

    result = []
    for row in connection.execute(
        """
        SELECT forecast_id, match_id, model_version, forecast_date, kickoff_time,
               competition, home_team, away_team, generated_at,
               publication_status, forecast_json
        FROM forecast_archive WHERE forecast_date = ?
        ORDER BY generated_at DESC, competition, home_team
        """,
        (forecast_date,),
    ).fetchall():
        item = dict(row)
        item["forecast"] = json.loads(item.pop("forecast_json"))
        result.append(item)
    return result


PERFORMANCE_WINDOW_DAYS = 90


def settled_forecast_performance(
    connection, *, minimum_competition_sample: int = 30
) -> dict[str, Any]:
    """Evaluate immutable forecast snapshots; descriptive only, never promotes models.

    Per-family metrics use every valid snapshot for that family. The separate
    matched_sample section uses only snapshots containing valid probabilities
    from all four families, preventing unequal coverage from masquerading as a
    head-to-head comparison. Competition results are suppressed below the
    configured minimum sample.
    """
    from app.data_quality import unique_completed_history
    from app.storage import load_matches

    trusted_results = unique_completed_history(load_matches(connection))
    results_by_match_id = {
        row["match_id"]: row
        for row in trusted_results
        if row.get("match_id")
    }

    if isinstance(connection, sqlite3.Connection):
        archive_rows = [
            dict(row)
            for row in connection.execute(
                """
                SELECT forecast_id, match_id, model_version, competition,
                       generated_at, forecast_json
                FROM forecast_archive
                ORDER BY generated_at, forecast_id
                """
            ).fetchall()
        ]
        forecast_records = []
        for row in archive_rows:
            try:
                forecast = json.loads(row.pop("forecast_json"))
            except (TypeError, ValueError, json.JSONDecodeError):
                forecast = {}
            row["forecast"] = forecast
            forecast_records.append(row)
    else:
        forecast_records = []
        # A rolling window keeps daily reads flat as the archive grows.
        since = (
            date.fromisoformat(forecast_calendar_date())
            - timedelta(days=PERFORMANCE_WINDOW_DAYS)
        ).isoformat()
        for document in connection.collection("forecast_archive").where(
            "forecast_date", ">=", since
        ).stream():
            record = document.to_dict() or {}
            record["forecast_id"] = document.id
            forecast_records.append(record)

    rows = []
    for record in forecast_records:
        actual = results_by_match_id.get(record.get("match_id"))
        if actual is None:
            continue
        rows.append({
            "forecast_id": record.get("forecast_id"),
            "match_id": record.get("match_id"),
            "model_version": record.get("model_version") or "unknown",
            "competition": record.get("competition") or "Unknown",
            "generated_at": record.get("generated_at") or "",
            "forecast": record.get("forecast") if isinstance(record.get("forecast"), dict) else {},
            "home_goals": actual["home_goals"],
            "away_goals": actual["away_goals"],
        })

    rows.sort(key=lambda row: (str(row["generated_at"]), str(row["forecast_id"])))

    core = ("poisson", "dixon_coles", "elo", "ml_logistic")
    families = MODEL_FAMILIES

    def new_metrics():
        return {
            "count": 0, "brier": [], "log_loss": [], "outcome_hits": 0,
            "exact_hits": 0, "actual_score_log_loss": [],
            "calibration": [[], [], []],
        }

    def add_result(metrics, model, probabilities, actual, actual_score, actual_home, actual_away, family):
        metrics["count"] += 1
        metrics["brier"].append(sum(
            (p - (1.0 if index == actual else 0.0)) ** 2
            for index, p in enumerate(probabilities)
        ))
        metrics["log_loss"].append(-log(max(probabilities[actual], 1e-15)))
        metrics["outcome_hits"] += int(max(range(3), key=lambda index: probabilities[index]) == actual)
        for index, probability in enumerate(probabilities):
            metrics["calibration"][index].append(
                (probability, 1.0 if index == actual else 0.0)
            )
        if family in SCORE_FAMILIES:
            metrics["exact_hits"] += int(model.get("most_likely_score") == actual_score)
            score_rows = model.get("score_probabilities")
            if isinstance(score_rows, list):
                actual_probability = 0.0
                for item in score_rows:
                    try:
                        if int(item["home_goals"]) == actual_home and int(item["away_goals"]) == actual_away:
                            candidate = float(item["probability"])
                            if isfinite(candidate) and 0.0 <= candidate <= 1.0:
                                actual_probability = candidate
                            break
                    except (KeyError, TypeError, ValueError):
                        continue
                metrics["actual_score_log_loss"].append(-log(max(actual_probability, 1e-15)))

    def summarize(metrics, family):
        count = metrics["count"]
        calibration = {}
        for index, label in enumerate(("home_win", "draw", "away_win")):
            pairs = metrics["calibration"][index]
            bins = []
            for bin_index in range(10):
                lower, upper = bin_index / 10, (bin_index + 1) / 10
                selected = [
                    pair for pair in pairs
                    if lower <= pair[0] < upper or (bin_index == 9 and pair[0] == 1.0)
                ]
                if selected:
                    bins.append({
                        "lower": lower, "upper": upper, "count": len(selected),
                        "mean_predicted": sum(p[0] for p in selected) / len(selected),
                        "observed_frequency": sum(p[1] for p in selected) / len(selected),
                    })
            calibration[label] = {"bins": bins}
        return {
            "evaluated_matches": count,
            "brier_score": sum(metrics["brier"]) / count if count else None,
            "log_loss": sum(metrics["log_loss"]) / count if count else None,
            "outcome_accuracy": metrics["outcome_hits"] / count if count else None,
            "exact_score_hits": metrics["exact_hits"] if count and family in SCORE_FAMILIES else None,
            "exact_score_hit_rate": metrics["exact_hits"] / count if count and family in SCORE_FAMILIES else None,
            "actual_score_log_loss": (
                sum(metrics["actual_score_log_loss"]) / len(metrics["actual_score_log_loss"])
                if metrics["actual_score_log_loss"] else None
            ),
            "calibration": calibration,
        }

    overall = {family: new_metrics() for family in families}
    matched = {family: new_metrics() for family in families}
    by_competition: dict[str, dict[str, dict[str, Any]]] = {}
    competition_matched: dict[str, dict[str, Any]] = {}
    matched_count = 0
    version_counts: dict[str, int] = {}
    invalid_probability_count = 0

    for row in rows:
        forecast = row["forecast"]
        actual_home, actual_away = int(row["home_goals"]), int(row["away_goals"])
        actual = 0 if actual_home > actual_away else 1 if actual_home == actual_away else 2
        actual_score = f"{actual_home}-{actual_away}"
        valid = {}

        for family in families:
            model = forecast.get(family)
            if not isinstance(model, dict):
                continue
            try:
                probabilities = [float(model[key]) for key in ("home_win", "draw", "away_win")]
            except (KeyError, TypeError, ValueError):
                invalid_probability_count += 1
                continue
            if (
                any(not isfinite(p) or not 0.0 <= p <= 1.0 for p in probabilities)
                or abs(sum(probabilities) - 1.0) > 1e-5
            ):
                invalid_probability_count += 1
                continue
            valid[family] = (model, probabilities)
            add_result(
                overall[family], model, probabilities, actual, actual_score,
                actual_home, actual_away, family,
            )

        competition = row["competition"] or "Unknown"
        if competition not in by_competition:
            by_competition[competition] = {family: new_metrics() for family in families}
            competition_matched[competition] = {family: new_metrics() for family in families}
        for family, (model, probabilities) in valid.items():
            add_result(
                by_competition[competition][family], model, probabilities, actual,
                actual_score, actual_home, actual_away, family,
            )

        if all(family in valid for family in core):
            matched_count += 1
            for family, (model, probabilities) in valid.items():
                add_result(
                    matched[family], model, probabilities, actual, actual_score,
                    actual_home, actual_away, family,
                )
                add_result(
                    competition_matched[competition][family], model, probabilities,
                    actual, actual_score, actual_home, actual_away, family,
                )

        version = row["model_version"]
        version_counts[version] = version_counts.get(version, 0) + 1

    competition_report = {}
    for competition, family_metrics in sorted(by_competition.items()):
        common_metrics = competition_matched[competition]
        common_count = common_metrics[core[0]]["count"]
        if common_count < minimum_competition_sample:
            competition_report[competition] = {
                "withheld": True,
                "reason": f"Fewer than {minimum_competition_sample} matched forecasts; sample too small.",
                "available_family_samples": {
                    family: metrics["count"] for family, metrics in family_metrics.items()
                },
                "matched_sample_count": common_count,
            }
        else:
            competition_report[competition] = {
                "withheld": False,
                "matched_sample_count": common_count,
                "models": {
                    family: summarize(metrics, family) for family, metrics in common_metrics.items()
                },
                "note": "All model metrics use the same fixtures within this competition.",
            }

    return {
        "evaluated": True,
        "archived_forecast_count": len(forecast_records),
        "settled_forecast_count": len(rows),
        "unsettled_or_untrusted_forecast_count": len(forecast_records) - len(rows),
        "invalid_model_probability_records": invalid_probability_count,
        "matched_fixture_count_all_families": matched_count,
        "models": {family: summarize(metrics, family) for family, metrics in overall.items()},
        "matched_sample": {
            "evaluated_forecast_count": matched_count,
            "models": {family: summarize(metrics, family) for family, metrics in matched.items()},
            "comparison_warning": "These metrics use only forecast snapshots with valid probabilities from every candidate family.",
        },
        "competition_breakdown": competition_report,
        "minimum_competition_sample": minimum_competition_sample,
        "model_versions": version_counts,
        "sample_size_warning": "Descriptive only; small samples do not establish model superiority.",
        "note": (
            "Brier and log loss use 1X2 probabilities. Actual-score log loss is available "
            "only where a stored score matrix exists. This report never promotes a model "
            "or enables publication. Settlement uses only unique, trusted completed results; "
            "conflicting and possible rescheduled fixtures are excluded."
        ),
    }