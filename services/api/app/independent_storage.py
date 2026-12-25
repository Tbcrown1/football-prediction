"""Append-only storage isolated from the original forecast archive."""
from __future__ import annotations

from datetime import date, datetime, timezone
from hashlib import sha256
import re
import json
import sqlite3
from typing import Any, Iterable, Mapping

from app.independent_predictions import FixtureIdentity


def _date_key(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("match_date must be an ISO calendar date.")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("match_date must use YYYY-MM-DD format.")
    return value


def _fixture_key(value: Mapping[str, Any]) -> str:
    identity = FixtureIdentity.from_mapping(value, require_kickoff=True)
    return "|".join((identity.competition, identity.match_date, identity.home_team, identity.away_team))


def _json_payload(value: Mapping[str, Any]) -> str:
    return json.dumps(dict(value), separators=(",", ":"), sort_keys=True, allow_nan=False)


def initialize_independent_storage(connection) -> None:
    """Create only new isolated tables; existing forecast tables are untouched."""
    if not isinstance(connection, sqlite3.Connection):
        return
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS independent_agreement_observations (
            record_id TEXT PRIMARY KEY,
            match_date TEXT NOT NULL,
            fixture_key TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_independent_agreement_observations_date
            ON independent_agreement_observations(match_date, fixture_key);

        CREATE TABLE IF NOT EXISTS independent_agreement_publications (
            publication_id TEXT PRIMARY KEY,
            match_date TEXT NOT NULL,
            fixture_key TEXT NOT NULL,
            version INTEGER NOT NULL,
            published_at TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE(fixture_key, version)
        );
        CREATE INDEX IF NOT EXISTS idx_independent_agreement_publications_date
            ON independent_agreement_publications(match_date, published_at);

        CREATE TABLE IF NOT EXISTS independent_high_confidence_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            match_date TEXT NOT NULL,
            created_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_independent_high_confidence_date
            ON independent_high_confidence_snapshots(match_date, created_at);

        CREATE TABLE IF NOT EXISTS independent_prediction_settlements (
            settlement_id TEXT PRIMARY KEY,
            match_date TEXT NOT NULL,
            board_type TEXT NOT NULL,
            snapshot_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            settled_at TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE(board_type, snapshot_id, version)
        );
        CREATE INDEX IF NOT EXISTS idx_independent_settlements_date
            ON independent_prediction_settlements(match_date, board_type, settled_at);
        """
    )
    connection.commit()


def _append(connection, collection_name: str, table_name: str, record_id: str, match_date: str, fixture_key: str, timestamp: str, payload: Mapping[str, Any]) -> bool:
    serialized = _json_payload(payload)
    if isinstance(connection, sqlite3.Connection):
        cursor = connection.execute(
            f"INSERT OR IGNORE INTO {table_name} "
            f"({ 'publication_id' if table_name == 'independent_agreement_publications' else 'snapshot_id' if table_name == 'independent_high_confidence_snapshots' else 'record_id' }, match_date, "
            f"{'fixture_key, version, published_at' if table_name == 'independent_agreement_publications' else 'fixture_key, observed_at' if table_name == 'independent_agreement_observations' else 'created_at'}, payload_json) "
            f"VALUES ({','.join('?' for _ in range(6 if table_name == 'independent_agreement_publications' else 4 if table_name == 'independent_high_confidence_snapshots' else 5))})",
            (
                (record_id, match_date, fixture_key, int(payload["version"]), timestamp, serialized)
                if table_name == "independent_agreement_publications"
                else (record_id, match_date, timestamp, serialized)
                if table_name == "independent_high_confidence_snapshots"
                else (record_id, match_date, fixture_key, timestamp, serialized)
            ),
        )
        connection.commit()
        return cursor.rowcount == 1

    from google.api_core.exceptions import AlreadyExists
    document = connection.collection(collection_name).document(record_id)
    try:
        document.create({**dict(payload), "record_id": record_id, "match_date": match_date})
        return True
    except AlreadyExists:
        return False


def save_agreement_observations(connection, observations: Iterable[Mapping[str, Any]]) -> int:
    inserted = 0
    for observation in observations:
        fixture_key = _fixture_key(observation)
        match_date = _date_key(observation.get("match_date"))
        provider = observation.get("provider_id")
        prediction_id = observation.get("provider_prediction_id")
        observed_at = observation.get("observed_at")
        score = observation.get("predicted_score")
        if not all(isinstance(item, str) and item.strip() for item in (provider, prediction_id, observed_at, score, observation.get("provider_updated_at"))):
            raise ValueError("Provider observation is missing required provenance fields.")
        try:
            observed_timestamp = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("observed_at must be an ISO timestamp.") from exc
        if observed_timestamp.tzinfo is None:
            raise ValueError("observed_at must include a timezone.")
        if not re.fullmatch(r"(0|[1-9][0-9]*)-(0|[1-9][0-9]*)", score):
            raise ValueError("predicted_score must be a valid exact scoreline.")
        digest = sha256(f"{provider}|{prediction_id}|{observation.get('provider_updated_at')}|{score}|{observation.get('predicted_score_probability')}".encode()).hexdigest()
        payload = {**dict(observation), "fixture_key": fixture_key, "record_id": digest}
        inserted += int(_append(
            connection, "independent_agreement_observations",
            "independent_agreement_observations", digest, match_date, fixture_key, observed_at, payload,
        ))
    return inserted


def save_agreement_publication(connection, publication: Mapping[str, Any]) -> bool:
    match_date = _date_key(publication.get("match_date"))
    fixture_key = publication.get("fixture_key")
    version = publication.get("version")
    published_at = publication.get("published_at")
    score = publication.get("agreed_score")
    if not isinstance(fixture_key, str) or not fixture_key.strip():
        raise ValueError("fixture_key is required.")
    if type(version) is not int or version < 1:
        raise ValueError("publication version must be a positive integer.")
    if not isinstance(score, str) or not score.strip():
        raise ValueError("agreed_score is required.")
    if not isinstance(published_at, str) or not published_at.strip():
        raise ValueError("published_at is required.")
    publication_id = sha256(f"{fixture_key}|{version}".encode()).hexdigest()
    payload = {**dict(publication), "publication_id": publication_id}
    return _append(
        connection, "independent_agreement_publications",
        "independent_agreement_publications", publication_id, match_date, fixture_key, published_at, payload,
    )


def save_high_confidence_snapshot(connection, snapshot: Mapping[str, Any]) -> bool:
    match_date = _date_key(snapshot.get("match_date"))
    match_id = snapshot.get("match_id")
    model_version = snapshot.get("model_version")
    created_at = snapshot.get("created_at")
    if not all(isinstance(item, str) and item.strip() for item in (match_id, model_version, created_at)):
        raise ValueError("High-confidence snapshot identity fields are required.")
    snapshot_id = sha256(f"{match_id}|{model_version}|{match_date}".encode()).hexdigest()
    payload = {**dict(snapshot), "snapshot_id": snapshot_id}
    return _append(
        connection, "independent_high_confidence_snapshots",
        "independent_high_confidence_snapshots", snapshot_id, match_date, "", created_at, payload,
    )


def _list_by_date(connection, collection_name: str, table_name: str, id_field: str, match_date: str) -> list[dict[str, Any]]:
    match_date = _date_key(match_date)
    if isinstance(connection, sqlite3.Connection):
        rows = connection.execute(
            f"SELECT {id_field}, payload_json FROM {table_name} WHERE match_date = ?",
            (match_date,),
        ).fetchall()
        result = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            payload[id_field] = row[id_field]
            result.append(payload)
        return result
    documents = connection.collection(collection_name).where("match_date", "==", match_date).stream()
    return [document.to_dict() or {} for document in documents]


def list_agreement_observations(connection, match_date: str) -> list[dict[str, Any]]:
    return _list_by_date(connection, "independent_agreement_observations", "independent_agreement_observations", "record_id", match_date)


def list_agreement_publications(connection, match_date: str) -> list[dict[str, Any]]:
    return _list_by_date(connection, "independent_agreement_publications", "independent_agreement_publications", "publication_id", match_date)


def list_high_confidence_snapshots(connection, match_date: str) -> list[dict[str, Any]]:
    return _list_by_date(connection, "independent_high_confidence_snapshots", "independent_high_confidence_snapshots", "snapshot_id", match_date)


def save_independent_settlement(connection, settlement: Mapping[str, Any]) -> bool:
    """Append a separately versioned settlement event; never edit its prediction."""
    match_date = _date_key(settlement.get("match_date"))
    board_type = settlement.get("board_type")
    snapshot_id = settlement.get("snapshot_id")
    version = settlement.get("version")
    settled_at = settlement.get("settled_at")
    actual_score = settlement.get("actual_score")
    is_correct = settlement.get("is_correct")
    if board_type not in ("agreement", "high_confidence"):
        raise ValueError("board_type must be agreement or high_confidence.")
    if not isinstance(snapshot_id, str) or not snapshot_id.strip():
        raise ValueError("snapshot_id is required.")
    if type(version) is not int or version < 1:
        raise ValueError("settlement version must be a positive integer.")
    if not isinstance(settled_at, str) or not settled_at.strip():
        raise ValueError("settled_at is required.")
    try:
        settled_timestamp = datetime.fromisoformat(settled_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("settled_at must be an ISO timestamp.") from exc
    if settled_timestamp.tzinfo is None:
        raise ValueError("settled_at must include a timezone.")
    if not isinstance(actual_score, str) or not re.fullmatch(r"(0|[1-9][0-9]*)-(0|[1-9][0-9]*)", actual_score):
        raise ValueError("actual_score must be a valid exact scoreline.")
    if type(is_correct) is not bool:
        raise ValueError("is_correct must be boolean.")
    settlement_id = sha256(f"{board_type}|{snapshot_id}|{version}".encode()).hexdigest()
    payload = {**dict(settlement), "settlement_id": settlement_id}
    serialized = _json_payload(payload)
    if isinstance(connection, sqlite3.Connection):
        cursor = connection.execute(
            "INSERT OR IGNORE INTO independent_prediction_settlements "
            "(settlement_id, match_date, board_type, snapshot_id, version, settled_at, payload_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (settlement_id, match_date, board_type, snapshot_id, version, settled_at, serialized),
        )
        connection.commit()
        return cursor.rowcount == 1

    from google.api_core.exceptions import AlreadyExists
    document = connection.collection("independent_prediction_settlements").document(settlement_id)
    try:
        document.create({**payload, "match_date": match_date})
        return True
    except AlreadyExists:
        return False


def list_independent_settlements(connection, match_date: str, board_type: str | None = None) -> list[dict[str, Any]]:
    match_date = _date_key(match_date)
    if isinstance(connection, sqlite3.Connection):
        if board_type:
            rows = connection.execute(
                "SELECT settlement_id, payload_json FROM independent_prediction_settlements WHERE match_date = ? AND board_type = ?",
                (match_date, board_type),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT settlement_id, payload_json FROM independent_prediction_settlements WHERE match_date = ?",
                (match_date,),
            ).fetchall()
        result = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            payload["settlement_id"] = row["settlement_id"]
            result.append(payload)
        return result
    documents = connection.collection("independent_prediction_settlements").where("match_date", "==", match_date).stream()
    result = [document.to_dict() or {} for document in documents]
    return [row for row in result if not board_type or row.get("board_type") == board_type]
