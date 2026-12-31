"""Governed, append-only publication of validated forecast snapshots."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from typing import Any

from app.data_quality import select_unique_upcoming, stale_competitions
from app.forecast_archive import list_forecast_snapshots_for_date
from app.forecasting import MODEL_FAMILIES, OUTCOMES
from app.storage import latest_model_evaluation, load_matches, source_health
from app.time_utils import forecast_calendar_date


DAILY_LIMIT = 10
POLICY_VERSION = 2
PICKS = {"home_win": "home", "draw": "draw", "away_win": "away"}


def publication_settings() -> dict[str, Any]:
    """Operator-tunable selection policy."""
    return {
        "horizon_days": int(os.getenv("PUBLISH_HORIZON_DAYS", "2")),
        "minimum_confidence": float(os.getenv("MIN_PICK_CONFIDENCE", "0.5")),
        "max_result_lag_days": int(os.getenv("MAX_RESULT_LAG_DAYS", "10")),
    }


def confidence_label(confidence: float) -> str:
    return "high" if confidence >= 0.65 else "medium" if confidence >= 0.55 else "low"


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


def _team_keys(record: dict[str, Any]) -> set[tuple[str, str, str]]:
    competition = str(record.get("competition") or "").strip().casefold()
    return {
        (competition, str(record.get("match_date")), str(record.get(field) or "").strip().casefold())
        for field in ("home_team", "away_team")
    }


def _public_forecast(forecast: dict[str, Any], model_name: str) -> dict[str, Any]:
    model = forecast[model_name]
    public = {key: model[key] for key in OUTCOMES}
    # Outcome-only models borrow goal markets from the fitted goal model.
    goals = model if "most_likely_score" in model else (
        forecast.get("dixon_coles_decay") or forecast.get("poisson") or {}
    )
    for key in ("btts_yes", "over_2_5", "most_likely_score", "score_probability"):
        if key in goals:
            public[key] = goals[key]
    for key in ("expected_home_goals", "expected_away_goals"):
        value = goals.get(key, forecast.get(key))
        if value is not None:
            public[key] = value
    return public


def publish_eligible_forecasts(
    connection,
    *,
    forecast_date: str | None = None,
    now: datetime | None = None,
    max_evaluation_age_days: int = 7,
    limit: int = DAILY_LIMIT,
) -> dict[str, Any]:
    """Publish the most confident valid forecasts, at most ten per match date.

    Publications are immutable. A later run only fills unused slots.
    """
    initialize_publications(connection)
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    target_date = forecast_date or forecast_calendar_date(current)
    settings = publication_settings()

    def blocked(reason: str) -> dict[str, Any]:
        return {"published": False, "published_count": 0, "reason": reason}

    evaluation = latest_model_evaluation(connection)
    if not evaluation:
        return blocked("No model evaluation is available.")

    governance = evaluation.get("governance") or {}
    model_name = governance.get("promoted_model")
    if governance.get("eligible") is not True or not model_name:
        return blocked(governance.get("reason") or "No model passed the promotion gates.")

    evaluated_at = _parse_datetime(evaluation.get("evaluated_at"))
    if evaluated_at is None or evaluated_at > current or current - evaluated_at > timedelta(days=max_evaluation_age_days):
        return blocked("The latest model evaluation is missing, future-dated, or too old.")

    fresh_sources = {
        source["source_url"]: source
        for source in source_health(connection)
        if source.get("fresh") is True and source.get("source_url")
    }
    if not fresh_sources:
        return blocked("Publication blocked because no factual data source is currently fresh.")

    matches = load_matches(connection)
    stale = stale_competitions(
        matches, forecast_date=target_date, max_lag_days=settings["max_result_lag_days"]
    )
    upcoming, _ = select_unique_upcoming(matches, forecast_date=target_date, now=current)
    current_fixtures = {row["match_id"]: row for row in upcoming}
    last_date = (
        date.fromisoformat(target_date) + timedelta(days=settings["horizon_days"])
    ).isoformat()

    candidates = list_forecast_snapshots_for_date(connection, target_date)
    rejected = {"source_provenance": 0, "missing_results": 0, "low_confidence": 0}
    records = []
    seen_matches = set()
    for candidate in candidates:
        match_id = candidate.get("match_id")
        if not match_id or match_id in seen_matches:
            continue
        seen_matches.add(match_id)  # the newest snapshot decides
        forecast = candidate.get("forecast") or {}
        fixture_date = forecast.get("match_date")
        try:
            date.fromisoformat(fixture_date)
        except (TypeError, ValueError):
            continue
        if not target_date <= fixture_date <= last_date:
            continue

        provenance = forecast.get("source_provenance") or {}
        source = fresh_sources.get(provenance.get("source_url"))
        fixture = current_fixtures.get(match_id)
        # A changed source file is fine while it still lists the same fixture.
        if source is None or not provenance.get("source_checksum") or (
            provenance.get("source_checksum") != source.get("checksum")
            and (fixture is None or fixture.get("match_date") != fixture_date)
        ):
            rejected["source_provenance"] += 1
            continue
        if candidate.get("competition") in stale:
            rejected["missing_results"] += 1
            continue
        home = str(candidate.get("home_team") or "").strip()
        away = str(candidate.get("away_team") or "").strip()
        if not home or not away or home.casefold() == away.casefold():
            continue
        kickoff_value = (fixture or {}).get("kickoff_time") or candidate.get("kickoff_time")
        # Same-day fixtures are published only when an explicit timezone-aware
        # kickoff timestamp proves the match has not started.
        if fixture_date == target_date:
            kickoff = _parse_datetime(kickoff_value) if _has_timezone(kickoff_value) else None
            if kickoff is None or kickoff <= current:
                continue
        model = forecast.get(model_name)
        if not _valid_probabilities(model):
            continue
        pick = max(OUTCOMES, key=lambda key: model[key])
        confidence = float(model[pick])
        if confidence < settings["minimum_confidence"]:
            rejected["low_confidence"] += 1
            continue
        others = [
            forecast[name] for name in MODEL_FAMILIES
            if name != "ensemble" and _valid_probabilities(forecast.get(name))
        ]
        payload = {
            "forecast_id": candidate.get("forecast_id"),
            "match_id": match_id,
            "forecast_date": target_date,
            "match_date": fixture_date,
            "kickoff_time": kickoff_value,
            "competition": candidate.get("competition"),
            "home_team": candidate.get("home_team"),
            "away_team": candidate.get("away_team"),
            "model": model_name,
            "model_version": candidate.get("model_version"),
            "policy_version": POLICY_VERSION,
            "pick": PICKS[pick],
            "confidence": confidence,
            "confidence_label": confidence_label(confidence),
            "models_agreeing": sum(1 for m in others if max(OUTCOMES, key=lambda k: m[k]) == pick),
            "models_compared": len(others),
            "data_source": "football-data.org" if "football-data.org" in str(provenance.get("source_url")) else "openfootball",
            "generated_at": candidate.get("generated_at"),
            "published_at": current.isoformat(),
            "forecast": _public_forecast(forecast, model_name),
        }
        json.dumps(payload, separators=(",", ":"), allow_nan=False)
        records.append(payload)

    # A club can appear in only one fixture per competition and calendar date.
    # Exclude every fixture involving a conflicting team; do not pick a winner.
    appearances: dict[tuple[str, str, str], int] = {}
    for record in records:
        for key in _team_keys(record):
            appearances[key] = appearances.get(key, 0) + 1
    safe_records = [
        record for record in records
        if all(appearances[key] == 1 for key in _team_keys(record))
    ]
    excluded_conflicts = len(records) - len(safe_records)
    safe_records.sort(key=lambda record: (
        -record["confidence"], -record["models_agreeing"],
        str(record.get("competition") or "").casefold(),
        str(record.get("home_team") or "").casefold(),
    ))

    daily_limit = max(1, min(int(limit), DAILY_LIMIT))
    selected: list[dict[str, Any]] = []
    totals: dict[str, int] = {}
    for match_date in sorted({record["match_date"] for record in safe_records}):
        existing = [
            item for item in _records_for_match_date(connection, match_date)
            if item.get("policy_version") == POLICY_VERSION
        ]
        taken_ids = {item.get("match_id") for item in existing}
        taken_teams = set().union(*(_team_keys(item) for item in existing))
        slots = daily_limit - len(taken_ids)
        chosen = [
            record for record in safe_records
            if record["match_date"] == match_date
            and record["match_id"] not in taken_ids
            and not _team_keys(record) & taken_teams
        ][:max(0, slots)]
        selected.extend(chosen)
        totals[match_date] = len(taken_ids) + len(chosen)

    summary = {
        "candidate_archive_count": len(candidates),
        "target_date_candidate_count": len(candidates),
        "source_provenance_rejected_count": rejected["source_provenance"],
        "missing_results_rejected_count": rejected["missing_results"],
        "low_confidence_rejected_count": rejected["low_confidence"],
        "competitions_withheld_for_missing_results": sorted(stale),
        "candidate_count": len(safe_records),
        "selected_count": len(selected),
        "publication_target_count": daily_limit,
        "excluded_conflicting_fixture_count": excluded_conflicts,
        "published_by_match_date": totals,
    }
    if not safe_records:
        return {
            **blocked("No eligible future fixtures remain after publication and fixture-integrity checks."),
            **summary,
        }

    inserted = 0
    evaluation_id = str(evaluation.get("evaluation_id") or "")
    for payload in selected:
        publication_id = _publication_key(payload["match_id"], payload["match_date"], f"policy-{POLICY_VERSION}")
        if not isinstance(connection, sqlite3.Connection):
            from google.api_core.exceptions import AlreadyExists
            try:
                connection.collection("published_forecasts").document(publication_id).create({
                    **payload,
                    "publication_id": publication_id,
                    "evaluation_id": evaluation_id,
                })
                inserted += 1
            except AlreadyExists:
                continue
        else:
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
    if isinstance(connection, sqlite3.Connection):
        connection.commit()

    total_published = sum(totals.values())
    return {
        **summary,
        "published": total_published > 0,
        "published_count": total_published,
        "newly_published_count": inserted,
        "model": model_name,
        "forecast_date": target_date,
        "reason": None if total_published else "No eligible candidates.",
    }


def _has_timezone(value: Any) -> bool:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False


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



def _records_for_match_date(connection, match_date: str) -> list[dict[str, Any]]:
    if not isinstance(connection, sqlite3.Connection):
        query = connection.collection("published_forecasts").where(
            "match_date", "==", match_date
        )
        return [document.to_dict() for document in query.stream()]
    rows = connection.execute(
        """SELECT payload_json FROM published_forecasts
           WHERE json_extract(payload_json, '$.match_date') = ?
           ORDER BY published_at DESC, match_id""",
        (match_date,),
    ).fetchall()
    return [json.loads(row["payload_json"]) for row in rows]


def list_published_forecasts_for_match_date(
    connection, *, match_date: str, limit: int = DAILY_LIMIT
) -> list[dict[str, Any]]:
    """Return the day's board: at most ten, most confident first."""
    initialize_publications(connection)
    date.fromisoformat(match_date)
    limit = max(1, min(int(limit), DAILY_LIMIT))
    records = _records_for_match_date(connection, match_date)
    # Once a date has picks from the current policy, older uncapped records for
    # that date are no longer shown.
    ranked = [r for r in records if r.get("policy_version") == POLICY_VERSION]

    safe = _safe_public_records(ranked or records)
    latest_by_match: dict[str, dict[str, Any]] = {}
    for record in sorted(
        safe, key=lambda item: str(item.get("published_at") or ""), reverse=True
    ):
        latest_by_match.setdefault(str(record["match_id"]), record)
    result = list(latest_by_match.values())
    result.sort(key=lambda item: (
        -float(item.get("confidence") or max(item["forecast"][key] for key in OUTCOMES)),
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
    records = list_published_forecasts_for_match_date(connection, match_date=forecast_date)
    return {
        "published": bool(records),
        "published_count": len(records),
        "forecast_date": forecast_date,
        "model": records[0].get("model") if records else None,
    }
