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
from app.time_utils import forecast_calendar_date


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


def _publication_key(match_id: str, forecast_date: str, model_version: str) -> str:
    return hashlib.sha256(
        f"{match_id}|{forecast_date}|{model_version}".encode()
    ).hexdigest()


def initialize_publications(connection) -> None:
    if not isinstance(connection, sqlite3.Connection):
        return

    table_sql = """
        CREATE TABLE IF NOT EXISTS published_forecasts (
            publication_id TEXT PRIMARY KEY,
            match_id TEXT NOT NULL,
            forecast_date TEXT NOT NULL,
            published_at TEXT NOT NULL,
            model_name TEXT NOT NULL,
            evaluation_id TEXT,
            payload_json TEXT NOT NULL
        )
    """
    connection.execute(table_sql)

    # Older releases enforced one row per match/date. That prevented a corrected,
    # versioned publication from replacing a legacy record that is now hidden by
    # public integrity filters. Preserve every old row while removing that
    # obsolete pair constraint; publication_id remains the idempotency key.
    unique_pair_constraint = False
    for index in connection.execute("PRAGMA index_list('published_forecasts')").fetchall():
        if not index["unique"]:
            continue
        columns = [
            row["name"]
            for row in connection.execute(
                f'PRAGMA index_info("{index["name"]}")'
            ).fetchall()
        ]
        if columns == ["match_id", "forecast_date"]:
            unique_pair_constraint = True
            break

    if unique_pair_constraint:
        connection.execute("DROP INDEX IF EXISTS idx_published_forecasts_date")
        connection.execute(
            "ALTER TABLE published_forecasts RENAME TO published_forecasts_legacy"
        )
        connection.execute(table_sql)
        connection.execute(
            """
            INSERT INTO published_forecasts(
                publication_id, match_id, forecast_date, published_at,
                model_name, evaluation_id, payload_json
            )
            SELECT publication_id, match_id, forecast_date, published_at,
                   model_name, evaluation_id, payload_json
            FROM published_forecasts_legacy
            """
        )
        connection.execute("DROP TABLE published_forecasts_legacy")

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
    limit: int = 10,
) -> dict[str, Any]:
    """Publish only the promoted model's valid forecasts; never mutate candidates."""
    initialize_publications(connection)
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    target_date = forecast_date or forecast_calendar_date(current)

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
    fresh_sources = {
        source.get("source_url"): source
        for source in sources
        if source.get("fresh") is True and source.get("source_url")
    }
    if not fresh_sources:
        return {"published": False, "published_count": 0,
                "reason": "Publication blocked because no factual data source is currently fresh."}

    candidates = list_forecast_snapshots(connection, limit=500)
    candidate_archive_count = len(candidates)
    target_date_candidate_count = 0
    source_provenance_rejected_count = 0
    records = []
    seen_matches = set()
    for candidate in candidates:
        if candidate.get("forecast_date") != target_date:
            continue
        target_date_candidate_count += 1
        match_id = candidate.get("match_id")
        if not match_id or match_id in seen_matches:
            continue
        forecast = candidate.get("forecast") or {}
        provenance = forecast.get("source_provenance") or {}
        source_url = provenance.get("source_url")
        source_checksum = provenance.get("source_checksum")
        current_source = fresh_sources.get(source_url)
        if (
            current_source is None
            or not source_checksum
            or source_checksum != current_source.get("checksum")
        ):
            source_provenance_rejected_count += 1
            continue
        fixture_date = forecast.get("match_date")
        if not isinstance(fixture_date, str) or fixture_date < target_date:
            continue
        try:
            date.fromisoformat(fixture_date)
        except ValueError:
            continue
        home_team = str(candidate.get("home_team") or "").strip()
        away_team = str(candidate.get("away_team") or "").strip()
        if not home_team or not away_team or home_team.casefold() == away_team.casefold():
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
            "match_date": fixture_date,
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

    # A club can appear in only one fixture per competition and calendar date.
    # Exclude every fixture involving a conflicting team; do not pick a winner.
    appearances: dict[tuple[str, str, str], int] = {}
    for record in records:
        competition_key = str(record.get("competition") or "").strip().casefold()
        for team in (record["home_team"], record["away_team"]):
            key = (competition_key, record["match_date"], team.strip().casefold())
            appearances[key] = appearances.get(key, 0) + 1
    safe_records = [
        record for record in records
        if all(
            appearances[(str(record.get("competition") or "").strip().casefold(),
                         record["match_date"], team.strip().casefold())] == 1
            for team in (record["home_team"], record["away_team"])
        )
    ]
    excluded_conflicts = len(records) - len(safe_records)
    eligible_candidate_count = len(safe_records)
    safe_records.sort(key=lambda record: (
        record["match_date"],
        str(record.get("competition") or "").casefold(),
        str(record.get("home_team") or "").casefold(),
        str(record.get("away_team") or "").casefold(),
    ))
    publication_limit = max(1, min(int(limit), 10))
    records = safe_records[:publication_limit]

    if not records:
        return {
            "published": False, "published_count": 0,
            "candidate_archive_count": candidate_archive_count,
            "target_date_candidate_count": target_date_candidate_count,
            "source_provenance_rejected_count": source_provenance_rejected_count,
            "candidate_count": eligible_candidate_count, "selected_count": 0,
            "publication_target_count": publication_limit,
            "excluded_conflicting_fixture_count": excluded_conflicts,
            "reason": "No eligible future fixtures remain after publication and fixture-integrity checks.",
        }

    inserted = 0
    evaluation_id = str(evaluation.get("evaluation_id") or "")
    if not isinstance(connection, sqlite3.Connection):
        from google.api_core.exceptions import AlreadyExists
        collection = connection.collection("published_forecasts")
        for payload in records:
            publication_id = _publication_key(payload["match_id"], target_date, str(payload.get("model_version") or "unknown"))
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
            publication_id = _publication_key(payload["match_id"], target_date, str(payload.get("model_version") or "unknown"))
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

    total_published = len(list_published_forecasts(
        connection, forecast_date=target_date, limit=500
    ))
    return {
        "published": total_published > 0,
        "published_count": total_published,
        "newly_published_count": inserted,
        "candidate_archive_count": candidate_archive_count,
        "target_date_candidate_count": target_date_candidate_count,
        "source_provenance_rejected_count": source_provenance_rejected_count,
        "candidate_count": eligible_candidate_count,
        "selected_count": len(records),
        "publication_target_count": publication_limit,
        "excluded_conflicting_fixture_count": excluded_conflicts,
        "model": model_name,
        "forecast_date": target_date,
        "reason": None if total_published else "No eligible candidates.",
    }


def list_published_forecasts(connection, *, forecast_date: str, limit: int = 10) -> list[dict[str, Any]]:
    initialize_publications(connection)
    limit = max(1, min(int(limit), 500))
    if not isinstance(connection, sqlite3.Connection):
        query = connection.collection("published_forecasts").where(
            "forecast_date", "==", forecast_date
        )
        records = [document.to_dict() for document in query.stream()]
        records.sort(key=lambda item: item.get("published_at") or "", reverse=True)
        return _safe_public_records(records)[:limit]

    rows = connection.execute(
        """SELECT payload_json FROM published_forecasts
           WHERE forecast_date = ? ORDER BY published_at DESC, match_id""",
        (forecast_date,),
    ).fetchall()
    return _safe_public_records(
        [json.loads(row["payload_json"]) for row in rows]
    )[:limit]



def list_published_forecasts_for_match_date(
    connection, *, match_date: str, limit: int = 500
) -> list[dict[str, Any]]:
    """Return the latest safe public forecast for each fixture on a match date."""
    date.fromisoformat(match_date)
    limit = max(1, min(int(limit), 500))
    if not isinstance(connection, sqlite3.Connection):
        query = connection.collection("published_forecasts").where(
            "match_date", "==", match_date
        )
        records = [document.to_dict() for document in query.stream()]
    else:
        rows = connection.execute(
            """SELECT payload_json FROM published_forecasts
               WHERE json_extract(payload_json, '$.match_date') = ?
               ORDER BY published_at DESC, match_id""",
            (match_date,),
        ).fetchall()
        records = [json.loads(row["payload_json"]) for row in rows]

    safe = _safe_public_records(records)
    # A fixture can have immutable publications from multiple forecast dates.
    # Show only its latest valid publication in the day view.
    latest_by_match: dict[str, dict[str, Any]] = {}
    for record in sorted(
        safe, key=lambda item: str(item.get("published_at") or ""), reverse=True
    ):
        latest_by_match.setdefault(str(record["match_id"]), record)
    result = list(latest_by_match.values())
    result.sort(key=lambda item: (
        str(item.get("kickoff_time") or "99:99"),
        str(item.get("competition") or "").casefold(),
        str(item.get("home_team") or "").casefold(),
    ))
    return result[:limit]



def _safe_public_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hide malformed legacy records, deduplicate versions, and reject team conflicts."""
    valid = []
    for record in records:
        match_date = record.get("match_date")
        competition = str(record.get("competition") or "").strip().casefold()
        home = str(record.get("home_team") or "").strip()
        away = str(record.get("away_team") or "").strip()
        if not record.get("match_id") or not record.get("forecast_date"):
            continue
        try:
            parsed_match_date = date.fromisoformat(match_date)
            parsed_forecast_date = date.fromisoformat(record.get("forecast_date"))
        except (TypeError, ValueError):
            continue
        if parsed_match_date < parsed_forecast_date:
            continue
        if not _valid_probabilities(record.get("forecast")):
            continue
        if not competition or not home or not away or home.casefold() == away.casefold():
            continue
        valid.append(record)

    # Different model versions may append a corrected forecast for the same
    # fixture/date. Expose only the newest valid version, never the legacy row.
    latest_by_fixture: dict[tuple[str, str], dict[str, Any]] = {}
    for record in sorted(
        valid, key=lambda item: str(item.get("published_at") or ""), reverse=True
    ):
        key = (str(record["match_id"]), str(record["forecast_date"]))
        latest_by_fixture.setdefault(key, record)

    eligible = list(latest_by_fixture.values())
    appearances: dict[tuple[str, str, str], int] = {}
    for record in eligible:
        competition = str(record.get("competition") or "").strip().casefold()
        for field in ("home_team", "away_team"):
            team = str(record.get(field) or "").strip().casefold()
            key = (competition, record["match_date"], team)
            appearances[key] = appearances.get(key, 0) + 1

    return [
        record for record in eligible
        if all(
            appearances[(
                str(record.get("competition") or "").strip().casefold(),
                record["match_date"],
                str(record.get(field) or "").strip().casefold(),
            )] == 1
            for field in ("home_team", "away_team")
        )
    ]


def publication_status(connection, *, forecast_date: str) -> dict[str, Any]:
    records = list_published_forecasts(connection, forecast_date=forecast_date)
    return {
        "published": bool(records),
        "published_count": len(records),
        "forecast_date": forecast_date,
        "model": records[0].get("model") if records else None,
    }
