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
    """Evaluate candidate forecasts only after the corresponding match is settled."""
    if not isinstance(connection, sqlite3.Connection):
        # A cross-collection join is intentionally not attempted in Firestore.
        # The daily evaluator can materialize this report from loaded match data.
        return {"evaluated": False, "reason": "Firestore performance join is not implemented."}

    rows = connection.execute(
        """
        SELECT f.forecast_id, f.model_version, f.forecast_json,
               m.home_goals, m.away_goals
        FROM forecast_archive AS f
        JOIN matches AS m ON m.match_id = f.match_id
        WHERE m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL
        ORDER BY f.generated_at
        """
    ).fetchall()
    by_model: dict[str, dict[str, int]] = {}
    for row in rows:
        forecast = json.loads(row["forecast_json"])
        model = by_model.setdefault(row["model_version"], {
            "settled_matches": 0, "exact_score_hits": 0, "outcome_hits": 0
        })
        model["settled_matches"] += 1
        actual_home, actual_away = int(row["home_goals"]), int(row["away_goals"])
        predicted = forecast.get("poisson", {}).get("most_likely_score")
        model["exact_score_hits"] += predicted == f"{actual_home}-{actual_away}"
        probs = forecast.get("poisson", {})
        predicted_outcome = max(
            ("home_win", "draw", "away_win"),
            key=lambda key: probs.get(key, 0.0),
        )
        actual_outcome = (
            "home_win" if actual_home > actual_away
            else "draw" if actual_home == actual_away else "away_win"
        )
        model["outcome_hits"] += predicted_outcome == actual_outcome

    return {
        "evaluated": True,
        "forecast_count": len(rows),
        "models": {
            name: {
                **metrics,
                "exact_score_hit_rate": (
                    metrics["exact_score_hits"] / metrics["settled_matches"]
                    if metrics["settled_matches"] else None
                ),
                "outcome_accuracy": (
                    metrics["outcome_hits"] / metrics["settled_matches"]
                    if metrics["settled_matches"] else None
                ),
            }
            for name, metrics in by_model.items()
        },
        "note": "Descriptive historical results only; not a promotion decision.",
    }
