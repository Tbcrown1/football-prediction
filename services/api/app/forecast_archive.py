"""Immutable forecast snapshots, separate from mutable factual match results."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


def forecast_id(match_id: str, model_version: str, forecast_date: str) -> str:
    """One immutable snapshot per fixture/model version/UTC forecast date."""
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
            .order_by("generated_at", direction="DESC")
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


def settled_forecast_performance(connection) -> dict[str, Any]:
    """Score immutable archived model outputs against settled factual results.

    Model-family metrics are calculated on the same fixture set when all three
    candidate families are present. SQLite only: Firestore joins remain explicitly
    unsupported until an equivalent indexed/materialized evaluator is implemented.
    """
    if not isinstance(connection, sqlite3.Connection):
        return {"evaluated": False, "reason": "Firestore performance evaluation is not implemented."}

    rows = connection.execute(
        """
        SELECT f.forecast_id, f.model_version, f.competition, f.forecast_json,
               m.home_goals, m.away_goals
        FROM forecast_archive AS f
        JOIN matches AS m ON m.match_id = f.match_id
        WHERE m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL
        ORDER BY f.generated_at, f.forecast_id
        """
    ).fetchall()

    families = ("poisson", "dixon_coles", "elo")
    scored: dict[str, dict[str, Any]] = {
        name: {"count": 0, "brier": [], "log_loss": [], "outcome_hits": 0,
               "exact_hits": 0, "actual_score_log_loss": [], "calibration": [[], [], []]}
        for name in families
    }
    matched_fixture_count = 0
    version_counts: dict[str, int] = {}

    def outcome_index(home: int, away: int) -> int:
        return 0 if home > away else 1 if home == away else 2

    for row in rows:
        forecast = json.loads(row["forecast_json"])
        actual_home, actual_away = int(row["home_goals"]), int(row["away_goals"])
        actual = outcome_index(actual_home, actual_away)
        actual_score = f"{actual_home}-{actual_away}"
        present = []
        for family in families:
            model = forecast.get(family)
            if not isinstance(model, dict):
                continue
            try:
                probs = [float(model[key]) for key in ("home_win", "draw", "away_win")]
            except (KeyError, TypeError, ValueError):
                continue
            if (any(not 0.0 <= p <= 1.0 for p in probs)
                    or abs(sum(probs) - 1.0) > 1e-5):
                continue
            present.append(family)
            metrics = scored[family]
            metrics["count"] += 1
            metrics["brier"].append(sum(
                (p - (1.0 if index == actual else 0.0)) ** 2
                for index, p in enumerate(probs)
            ))
            metrics["log_loss"].append(-log(max(probs[actual], 1e-15)))
            metrics["outcome_hits"] += max(range(3), key=lambda index: probs[index]) == actual
            for index, probability in enumerate(probs):
                metrics["calibration"][index].append(
                    (probability, 1.0 if index == actual else 0.0)
                )

            if family in ("poisson", "dixon_coles"):
                metrics["exact_hits"] += model.get("most_likely_score") == actual_score
                score_rows = model.get("score_probabilities")
                if isinstance(score_rows, list):
                    actual_probability = next((
                        float(item["probability"]) for item in score_rows
                        if int(item["home_goals"]) == actual_home
                        and int(item["away_goals"]) == actual_away
                    ), 0.0)
                    metrics["actual_score_log_loss"].append(
                        -log(max(actual_probability, 1e-15))
                    )
        if len(present) == len(families):
            matched_fixture_count += 1
        version = row["model_version"]
        version_counts[version] = version_counts.get(version, 0) + 1

    models = {}
    for family, metrics in scored.items():
        count = metrics["count"]
        calibration = {}
        for index, label in enumerate(("home_win", "draw", "away_win")):
            pairs = metrics["calibration"][index]
            bins = []
            for bin_index in range(10):
                lower, upper = bin_index / 10, (bin_index + 1) / 10
                selected = [pair for pair in pairs if lower <= pair[0] < upper
                            or (bin_index == 9 and pair[0] == 1.0)]
                if selected:
                    bins.append({
                        "lower": lower, "upper": upper, "count": len(selected),
                        "mean_predicted": sum(p[0] for p in selected) / len(selected),
                        "observed_frequency": sum(p[1] for p in selected) / len(selected),
                    })
            calibration[label] = {"bins": bins}
        models[family] = {
            "evaluated_matches": count,
            "brier_score": sum(metrics["brier"]) / count if count else None,
            "log_loss": sum(metrics["log_loss"]) / count if count else None,
            "outcome_accuracy": metrics["outcome_hits"] / count if count else None,
            "exact_score_hits": metrics["exact_hits"] if family != "elo" else None,
            "exact_score_hit_rate": metrics["exact_hits"] / count if count and family != "elo" else None,
            "actual_score_log_loss": (
                sum(metrics["actual_score_log_loss"]) / len(metrics["actual_score_log_loss"])
                if metrics["actual_score_log_loss"] else None
            ),
            "calibration": calibration,
        }

    return {
        "evaluated": True,
        "settled_forecast_count": len(rows),
        "matched_fixture_count_all_families": matched_fixture_count,
        "model_versions": version_counts,
        "models": models,
        "sample_size_warning": (
            "Descriptive only; small samples are not evidence of model superiority."
        ),
        "note": (
            "Brier and log loss use 1X2 probabilities. Actual-score log loss is reported "
            "only where a stored score probability matrix is available. These metrics "
            "do not promote a model or enable publication."
        ),
    }
