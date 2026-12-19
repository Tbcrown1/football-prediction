"""Governed, append-only publication of validated forecast snapshots."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from typing import Any

from app.forecast_archive import list_forecast_snapshots
from app.storage import latest_model_evaluation, source_health


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _publication_key(match_id: str, forecast_date: str) -> str:
    return hashlib.sha256(f"{match_id}|{forecast_date}".encode()).hexdigest()


def initialize_publications(connection) -> None:
    if not isinstance(connection, sqlite3.Connection):
        return
    connection.execute("""
        CREATE TABLE IF NOT EXISTS published_forecasts (
            publication_id TEXT PRIMARY KEY,
            match_id TEXT NOT NULL,
            forecast_date TEXT NOT NULL,
            published_at TEXT NOT NULL,
            model_name TEXT NOT NULL,
            evaluation_id TEXT,
            payload_json TEXT NOT NULL,
            UNIQUE(match_id, forecast_date)
        )
    """)
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_published_forecasts_date "
        "ON published_forecasts(forecast_date, published_at)"
    )
    connection.commit()


def _valid_probabilities(model: Any) -> bool:
    if not isinstance(model, dict):
        return False
    try:
        values = [float(model[key]) for key in ("home_win", "draw", "away_win")]
    except (KeyError, TypeError, ValueError):
        return False
    return (
        all(isfinite(value) and 0.0 <= value <= 1.0 for value in values)
        and abs(sum(values) - 1.0) <= 1e-5
    )


def publish_eligible_forecasts(
    connection,
    *,
    forecast_date: str | None = None,
    now: datetime | None = None,
    max_evaluation_age_days: int = 7,
) -> dict[str, Any]:
    """Publish only the promoted model's valid forecasts; never mutate candidates."""
    initialize_publications(connection)
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    target_date = forecast_date or current.date().isoformat()

    evaluation = latest_model_evaluation(connection)
    if not evaluation:
        return {"published": False, "published_count": 0, "reason": "No model evaluation is available."}

    governance = evaluation.get("governance") or {}
    model_name = governance.get("promoted_model")
    if governance.get("eligible") is not True or not model_name:
        return {"published": False, "published_count": 0,
                "reason": governance.get("reason") or "No model passed the promotion gates."}

    evaluated_at = _parse_datetime(evaluation.get("evaluated_at"))
    if evaluated_at is None or evaluated_at > current or current - evaluated_at > timedelta(days=max_evaluation_age_days):
        return {"published": False, "published_count": 0,
                "reason": "The latest model evaluation is missing, future-dated, or too old."}

    sources = source_health(connection)
    if not sources or any(not source.get("fresh") for source in sources):
        return {"published": False, "published_count": 0,
                "reason": "Publication blocked because one or more factual data sources are stale or unavailable."}

    candidates = list_forecast_snapshots(connection, limit=500)
    records = []
    seen_matches = set()
    for candidate in candidates:
        if candidate.get("forecast_date") != target_date:
            continue
        match_id = candidate.get("match_id")
        if not match_id or match_id in seen_matches:
            continue
        forecast = candidate.get("forecast") or {}
        fixture_date = forecast.get("match_date")
        if not isinstance(fixture_date, str) or fixture_date < target_date:
            continue
        # Same-day fixtures are published only when an explicit timezone-aware
        # kickoff timestamp proves the match has not started.
        if fixture_date == target_date:
            kickoff = _parse_datetime(candidate.get("kickoff_time"))
            if kickoff is None or kickoff <= current:
                continue
        model = forecast.get(model_name)
        if not _valid_probabilities(model):
            continue
        public_model = {
            key: model[key] for key in (
                "home_win", "draw", "away_win", "btts_yes", "over_2_5",
                "most_likely_score", "score_probability",
            ) if key in model
        }
        payload = {
            "forecast_id": candidate.get("forecast_id"),
            "match_id": match_id,
            "forecast_date": target_date,
            "kickoff_time": candidate.get("kickoff_time"),
            "competition": candidate.get("competition"),
            "home_team": candidate.get("home_team"),
            "away_team": candidate.get("away_team"),
            "model": model_name,
            "model_version": candidate.get("model_version"),
            "generated_at": candidate.get("generated_at"),
            "published_at": current.isoformat(),
            "forecast": public_model,
        }
        json.dumps(payload, separators=(",", ":"), allow_nan=False)
        records.append(payload)
        seen_matches.add(match_id)

    if not records:
        return {"published": False, "published_count": 0,
                "reason": "No future fixtures have valid forecasts from the promoted model."}

    inserted = 0
    evaluation_id = str(evaluation.get("evaluation_id") or "")
    if not isinstance(connection, sqlite3.Connection):
        from google.api_core.exceptions import AlreadyExists
        collection = connection.collection("published_forecasts")
        for payload in records:
            publication_id = _publication_key(payload["match_id"], target_date)
            document = collection.document(publication_id)
            try:
                document.create({
                    **payload,
                    "publication_id": publication_id,
                    "evaluation_id": evaluation_id,
                })
                inserted += 1
            except AlreadyExists:
                continue
    else:
        for payload in records:
            publication_id = _publication_key(payload["match_id"], target_date)
            cursor = connection.execute(
                """INSERT OR IGNORE INTO published_forecasts(
                    publication_id, match_id, forecast_date, published_at,
                    model_name, evaluation_id, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (publication_id, payload["match_id"], target_date,
                 current.isoformat(), model_name, evaluation_id,
                 json.dumps(payload, separators=(",", ":"), allow_nan=False)),
            )
            inserted += cursor.rowcount
        connection.commit()

    return {
        "published": inserted > 0 or bool(records),
        "published_count": inserted,
        "candidate_count": len(records),
        "model": model_name,
        "forecast_date": target_date,
        "reason": None if records else "No eligible candidates.",
    }


def list_published_forecasts(connection, *, forecast_date: str, limit: int = 100) -> list[dict[str, Any]]:
    initialize_publications(connection)
    limit = max(1, min(int(limit), 500))
    if not isinstance(connection, sqlite3.Connection):
        query = (
            connection.collection("published_forecasts")
            .where("forecast_date", "==", forecast_date)
            .limit(limit)
        )
        records = [document.to_dict() for document in query.stream()]
        records.sort(key=lambda item: item.get("published_at") or "", reverse=True)
        return records

    rows = connection.execute(
        """SELECT payload_json FROM published_forecasts
           WHERE forecast_date = ? ORDER BY published_at, match_id LIMIT ?""",
        (forecast_date, limit),
    ).fetchall()
    return [json.loads(row["payload_json"]) for row in rows]


def publication_status(connection, *, forecast_date: str) -> dict[str, Any]:
    records = list_published_forecasts(connection, forecast_date=forecast_date)
    return {
        "published": bool(records),
        "published_count": len(records),
        "forecast_date": forecast_date,
        "model": records[0].get("model") if records else None,
    }
