"""Append-only persistence and factual settlement for high-confidence selections."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from math import isfinite
from typing import Any, Mapping


VALID_SELECTIONS = {"home_win", "draw", "away_win"}


def initialize_high_confidence_store(connection) -> None:
    if not isinstance(connection, sqlite3.Connection):
        return
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS high_confidence_publications (
            publication_id TEXT PRIMARY KEY,
            match_id TEXT NOT NULL,
            match_date TEXT NOT NULL,
            published_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_high_confidence_match_date
            ON high_confidence_publications(match_date, published_at);

        CREATE TABLE IF NOT EXISTS high_confidence_settlements (
            publication_id TEXT PRIMARY KEY,
            match_id TEXT NOT NULL,
            settled_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    connection.commit()


def _validate_publication(record: Mapping[str, Any]) -> None:
    if not record.get("publication_id") or not record.get("match_id"):
        raise ValueError("A high-confidence publication requires stable publication and match IDs.")
    if record.get("selection") not in VALID_SELECTIONS:
        raise ValueError("Unsupported high-confidence selection.")
    probability = record.get("probability")
    if (
        not isinstance(probability, (int, float))
        or isinstance(probability, bool)
        or not isfinite(probability)
        or not 0.0 <= probability <= 1.0
    ):
        raise ValueError("High-confidence probability must be finite and between zero and one.")
    if not record.get("home_team") or not record.get("away_team"):
        raise ValueError("A high-confidence publication requires both teams.")
    if not record.get("match_date") or not record.get("forecast_date"):
        raise ValueError("A high-confidence publication requires fixture and forecast dates.")
    if not record.get("evaluation_id") or not record.get("evaluation_at"):
        raise ValueError("A high-confidence publication requires model-evaluation provenance.")
    provenance = record.get("source_provenance")
    if not isinstance(provenance, Mapping) or not provenance.get("source_url") or not provenance.get("source_checksum"):
        raise ValueError("A high-confidence publication requires verified source provenance.")
    models = record.get("supporting_models")
    if not isinstance(models, list) or len(models) < 2 or len(set(models)) != len(models):
        raise ValueError("A high-confidence publication requires distinct validated supporting models.")
    json.dumps(dict(record), separators=(",", ":"), allow_nan=False)


def save_high_confidence_publications(connection, records: list[dict[str, Any]]) -> int:
    """Insert independently governed public records once; existing rows never change."""
    if not records:
        return 0
    for record in records:
        _validate_publication(record)

    inserted = 0
    if not isinstance(connection, sqlite3.Connection):
        from google.api_core.exceptions import AlreadyExists
        collection = connection.collection("high_confidence_publications")
        for record in records:
            payload = {**record, "publication_status": "published"}
            try:
                collection.document(record["publication_id"]).create(payload)
                inserted += 1
            except AlreadyExists:
                continue
        return inserted

    for record in records:
        payload = {**record, "publication_status": "published"}
        cursor = connection.execute(
            """INSERT OR IGNORE INTO high_confidence_publications(
                publication_id, match_id, match_date, published_at, payload_json
            ) VALUES (?, ?, ?, ?, ?)""",
            (
                record["publication_id"], record["match_id"], record["match_date"],
                record["published_at"],
                json.dumps(payload, separators=(",", ":"), allow_nan=False),
            ),
        )
        inserted += cursor.rowcount
    connection.commit()
    return inserted


def _load_publications(connection) -> list[dict[str, Any]]:
    if not isinstance(connection, sqlite3.Connection):
        rows = []
        for document in connection.collection("high_confidence_publications").stream():
            rows.append(document.to_dict() or {})
        return rows
    rows = connection.execute(
        """SELECT payload_json FROM high_confidence_publications
           ORDER BY published_at DESC, publication_id"""
    ).fetchall()
    result = []
    for row in rows:
        try:
            result.append(json.loads(row["payload_json"]))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    return result


def _existing_settlement_ids(connection) -> set[str]:
    if not isinstance(connection, sqlite3.Connection):
        return {
            document.id
            for document in connection.collection("high_confidence_settlements").stream()
        }
    return {
        row["publication_id"]
        for row in connection.execute(
            "SELECT publication_id FROM high_confidence_settlements"
        ).fetchall()
    }


def settle_high_confidence_publications(
    connection,
    trusted_results: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> int:
    """Append a settlement only when a trusted factual result matches the fixture identity."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")
    settled_at = current.astimezone(timezone.utc).isoformat()
    results = {
        row.get("match_id"): row
        for row in trusted_results
        if row.get("match_id") and row.get("home_goals") is not None
        and row.get("away_goals") is not None
    }
    existing = _existing_settlement_ids(connection)
    inserted = 0

    for publication in _load_publications(connection):
        publication_id = publication.get("publication_id")
        if not publication_id or publication_id in existing:
            continue
        actual = results.get(publication.get("match_id"))
        if actual is None:
            continue
        if (
            actual.get("match_date") != publication.get("match_date")
            or actual.get("competition") != publication.get("competition")
            or actual.get("home_team") != publication.get("home_team")
            or actual.get("away_team") != publication.get("away_team")
        ):
            continue
        home_goals, away_goals = actual.get("home_goals"), actual.get("away_goals")
        if (
            type(home_goals) is not int or home_goals < 0
            or type(away_goals) is not int or away_goals < 0
        ):
            continue
        actual_outcome = (
            "home_win" if home_goals > away_goals
            else "away_win" if away_goals > home_goals
            else "draw"
        )
        settlement = {
            "publication_id": publication_id,
            "match_id": publication["match_id"],
            "actual_home_goals": home_goals,
            "actual_away_goals": away_goals,
            "actual_outcome": actual_outcome,
            "outcome_correct": actual_outcome == publication.get("selection"),
            "status": "correct" if actual_outcome == publication.get("selection") else "incorrect",
            "settled_at": settled_at,
        }
        if not isinstance(connection, sqlite3.Connection):
            from google.api_core.exceptions import AlreadyExists
            try:
                connection.collection("high_confidence_settlements").document(
                    publication_id
                ).create(settlement)
                inserted += 1
                existing.add(publication_id)
            except AlreadyExists:
                existing.add(publication_id)
            continue

        cursor = connection.execute(
            """INSERT OR IGNORE INTO high_confidence_settlements(
                publication_id, match_id, settled_at, payload_json
            ) VALUES (?, ?, ?, ?)""",
            (
                publication_id, publication["match_id"], settled_at,
                json.dumps(settlement, separators=(",", ":"), allow_nan=False),
            ),
        )
        inserted += cursor.rowcount
        existing.add(publication_id)
    if isinstance(connection, sqlite3.Connection):
        connection.commit()
    return inserted


def list_high_confidence_publications(
    connection, *, match_date: str, limit: int = 500
) -> list[dict[str, Any]]:
    """Read a date board and attach pending/correct/incorrect settlement status."""
    limit = max(1, min(int(limit), 500))
    if not isinstance(connection, sqlite3.Connection):
        query = connection.collection("high_confidence_publications").where(
            "match_date", "==", match_date
        )
        publications = [document.to_dict() or {} for document in query.stream()]
        settlements = {}
        for publication in publications:
            publication_id = publication.get("publication_id")
            if not publication_id:
                continue
            document = connection.collection("high_confidence_settlements").document(
                publication_id
            ).get()
            if document.exists:
                settlements[publication_id] = document.to_dict() or {}
    else:
        rows = connection.execute(
            """SELECT payload_json FROM high_confidence_publications
               WHERE match_date = ? ORDER BY published_at DESC, publication_id""",
            (match_date,),
        ).fetchall()
        publications = []
        for row in rows:
            try:
                publications.append(json.loads(row["payload_json"]))
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
        settlement_rows = connection.execute(
            """SELECT publication_id, payload_json FROM high_confidence_settlements
               WHERE publication_id IN (
                   SELECT publication_id FROM high_confidence_publications
                   WHERE match_date = ?
               )""",
            (match_date,),
        ).fetchall()
        settlements = {}
        for row in settlement_rows:
            try:
                settlements[row["publication_id"]] = json.loads(row["payload_json"])
            except (TypeError, ValueError, json.JSONDecodeError):
                continue

    result = []
    for item in publications:
        publication_id = item.get("publication_id")
        settlement = settlements.get(publication_id)
        result.append({
            key: item.get(key) for key in (
                "publication_id", "match_id", "forecast_date", "match_date",
                "kickoff_time", "competition", "home_team", "away_team",
                "selection", "probability", "supporting_models", "published_at",
            )
        } | {
            "settlement_status": settlement.get("status") if settlement else "pending",
            "actual_home_goals": settlement.get("actual_home_goals") if settlement else None,
            "actual_away_goals": settlement.get("actual_away_goals") if settlement else None,
            "settled_at": settlement.get("settled_at") if settlement else None,
        })
    result.sort(key=lambda item: (
        str(item.get("kickoff_time") or "99:99"),
        str(item.get("competition") or "").casefold(),
        str(item.get("home_team") or "").casefold(),
    ))
    return result[:limit]
