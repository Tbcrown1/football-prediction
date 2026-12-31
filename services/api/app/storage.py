
"""SQLite and Firestore persistence for the autonomous football pipeline."""
from __future__ import annotations

import json
import os
import sqlite3
from hashlib import sha256
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import bundles

PRIMARY_SOURCE = "football-data.org"
DEFAULT_DB = Path(os.getenv("FOOTBALL_DB_PATH", "data/football.sqlite3"))


def connect(db_path: str | Path | None = None):
    # An explicit path is an explicit request for an isolated local SQLite
    # database. This takes precedence over the process-wide backend setting so
    # tests and one-off local tools cannot accidentally write to production.
    if db_path is None and os.getenv("FOOTBALL_STORAGE_BACKEND", "sqlite").lower() == "firestore":
        try:
            from google.cloud import firestore
        except ImportError as exc:
            raise RuntimeError(
                "Firestore backend selected but google-cloud-firestore "
                "is not installed."
            ) from exc
        project_id = os.getenv("GOOGLE_CLOUD_PROJECT") or None
        database_id = os.getenv("FIRESTORE_DATABASE_ID", "(default)")
        return firestore.Client(
            project=project_id,
            database=database_id,
        )

    path = Path(db_path) if db_path else DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    return connection


def initialize(connection) -> None:
    if not isinstance(connection, sqlite3.Connection):
        return

    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS matches (
            match_id TEXT PRIMARY KEY,
            competition TEXT NOT NULL,
            season TEXT NOT NULL,
            match_date TEXT NOT NULL,
            kickoff_time TEXT,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            home_goals INTEGER,
            away_goals INTEGER,
            source TEXT NOT NULL,
            source_url TEXT NOT NULL,
            first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (home_goals IS NULL OR home_goals >= 0),
            CHECK (away_goals IS NULL OR away_goals >= 0)
        );

        CREATE TABLE IF NOT EXISTS match_observations (
            observation_id TEXT PRIMARY KEY,
            match_id TEXT NOT NULL,
            competition TEXT NOT NULL,
            season TEXT NOT NULL,
            match_date TEXT NOT NULL,
            kickoff_time TEXT,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            home_goals INTEGER,
            away_goals INTEGER,
            source TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_checksum TEXT NOT NULL DEFAULT '',
            observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (home_goals IS NULL OR home_goals >= 0),
            CHECK (away_goals IS NULL OR away_goals >= 0)
        );

        CREATE INDEX IF NOT EXISTS idx_observations_fixture
            ON match_observations(competition, season, match_date, home_team, away_team);

        CREATE INDEX IF NOT EXISTS idx_matches_comp_date
            ON matches(competition, match_date);

        CREATE INDEX IF NOT EXISTS idx_matches_teams_date
            ON matches(home_team, away_team, match_date);

        CREATE TABLE IF NOT EXISTS source_snapshots (
            source_url TEXT PRIMARY KEY,
            checksum TEXT NOT NULL,
            fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            row_count INTEGER NOT NULL,
            status TEXT NOT NULL,
            last_attempt_at TEXT,
            last_attempt_status TEXT,
            last_error TEXT
        );

        CREATE TABLE IF NOT EXISTS model_evaluations (
            evaluation_id INTEGER PRIMARY KEY AUTOINCREMENT,
            evaluated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            match_count INTEGER NOT NULL,
            report_json TEXT NOT NULL,
            governance_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS forecast_performance_snapshots (
            snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
            generated_at TEXT NOT NULL,
            report_json TEXT NOT NULL
        );
        """
    )

    # Migrate databases created before attempt tracking was introduced.
    columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(source_snapshots)"
        ).fetchall()
    }

    migrations = {
        "last_attempt_at": "TEXT",
        "last_attempt_status": "TEXT",
        "last_error": "TEXT",
    }

    for column, definition in migrations.items():
        if column not in columns:
            connection.execute(
                f"ALTER TABLE source_snapshots ADD COLUMN {column} {definition}"
            )

    connection.execute(
        """
        UPDATE source_snapshots
        SET last_attempt_at = fetched_at,
            last_attempt_status = status
        WHERE last_attempt_at IS NULL
        """
    )

    observation_columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(match_observations)"
        ).fetchall()
    }
    if "source_checksum" not in observation_columns:
        connection.execute(
            "ALTER TABLE match_observations ADD COLUMN source_checksum TEXT NOT NULL DEFAULT ''"
        )

    connection.commit()



def save_source_snapshot(
    connection,
    source_url: str,
    checksum: str,
    row_count: int,
    status: str = "ok",
    error: str | None = None,
) -> None:
    """Record fetch attempts without losing the last successful snapshot."""
    if status not in {"ok", "failed"}:
        raise ValueError("Status must be 'ok' or 'failed'.")

    if status == "ok":
        if error is not None:
            raise ValueError("Successful snapshots cannot contain an error.")

        if type(row_count) is not int or row_count < 0:
            raise ValueError("row_count must be a non-negative integer.")

        if not checksum:
            raise ValueError("A successful snapshot requires a checksum.")

    if not isinstance(connection, sqlite3.Connection):
        from google.cloud import firestore
        from hashlib import sha256

        document_id = sha256(source_url.encode("utf-8")).hexdigest()
        document = connection.collection(
            "source_snapshots"
        ).document(document_id)

        payload = {
            "source_url": source_url,
            "last_attempt_at": firestore.SERVER_TIMESTAMP,
            "last_attempt_status": status,
            "last_error": error if status == "failed" else None,
        }

        if status == "ok":
            payload.update({
                "checksum": checksum,
                "fetched_at": firestore.SERVER_TIMESTAMP,
                "row_count": row_count,
                "status": "ok",
            })
        else:
            existing = document.get()

            if not existing.exists:
                payload.update({
                    "checksum": "",
                    "fetched_at": None,
                    "row_count": 0,
                    "status": "failed",
                })

        document.set(payload, merge=True)
        return

    if status == "ok":
        connection.execute(
            """
            INSERT INTO source_snapshots (
                source_url, checksum, fetched_at, row_count, status,
                last_attempt_at, last_attempt_status, last_error
            )
            VALUES (
                ?, ?, CURRENT_TIMESTAMP, ?, 'ok',
                CURRENT_TIMESTAMP, 'ok', NULL
            )
            ON CONFLICT(source_url) DO UPDATE SET
                checksum = excluded.checksum,
                fetched_at = CURRENT_TIMESTAMP,
                row_count = excluded.row_count,
                status = 'ok',
                last_attempt_at = CURRENT_TIMESTAMP,
                last_attempt_status = 'ok',
                last_error = NULL
            """,
            (source_url, checksum, row_count),
        )
    else:
        connection.execute(
            """
            INSERT INTO source_snapshots (
                source_url, checksum, fetched_at, row_count, status,
                last_attempt_at, last_attempt_status, last_error
            )
            VALUES (
                ?, '', '', 0, 'failed',
                CURRENT_TIMESTAMP, 'failed', ?
            )
            ON CONFLICT(source_url) DO UPDATE SET
                last_attempt_at = CURRENT_TIMESTAMP,
                last_attempt_status = 'failed',
                last_error = excluded.last_error
            """,
            (source_url, error),
        )

    connection.commit()


def _match_observation_id(match: dict[str, Any]) -> str:
    """Stable content identity: changed scores/dates create a new observation."""
    fields = {
        key: match.get(key)
        for key in (
            "match_id", "competition", "season", "match_date", "kickoff_time",
            "home_team", "away_team", "home_goals", "away_goals", "source",
            "source_url", "source_checksum",
        )
    }
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(canonical.encode("utf-8")).hexdigest()


def upsert_matches(
    connection,
    matches: list[dict[str, Any]],
    *,
    source_checksum: str | None = None,
) -> int:
    """Persist every distinct source observation before updating the convenience view."""
    if not matches:
        return 0

    if not isinstance(connection, sqlite3.Connection):
        return _upsert_bundles(connection, matches, source_checksum or "")

    observed_at = datetime.now(timezone.utc).isoformat()
    observations = []
    for match in matches:
        observations.append({
            **match,
            "source_checksum": source_checksum or "",
            "observation_id": _match_observation_id({
                **match,
                "source_checksum": source_checksum or "",
            }),
            "observed_at": observed_at,
        })

    connection.executemany(
        """
        INSERT OR IGNORE INTO match_observations (
            observation_id, match_id, competition, season, match_date,
            kickoff_time, home_team, away_team, home_goals, away_goals,
            source, source_url, source_checksum, observed_at
        )
        VALUES (
            :observation_id, :match_id, :competition, :season, :match_date,
            :kickoff_time, :home_team, :away_team, :home_goals, :away_goals,
            :source, :source_url, :source_checksum, :observed_at
        )
        """,
        observations,
    )

    before_matches = connection.total_changes

    # Keep the existing matches collection/table as a latest-value convenience
    # view for compatibility. Model training reads the preserved observations.
    connection.executemany(
        """
        INSERT INTO matches (
            match_id, competition, season, match_date, kickoff_time,
            home_team, away_team, home_goals, away_goals, source, source_url
        )
        VALUES (
            :match_id, :competition, :season, :match_date, :kickoff_time,
            :home_team, :away_team, :home_goals, :away_goals, :source, :source_url
        )
        ON CONFLICT(match_id) DO UPDATE SET
            kickoff_time = excluded.kickoff_time,
            home_goals = COALESCE(excluded.home_goals, matches.home_goals),
            away_goals = COALESCE(excluded.away_goals, matches.away_goals),
            source_url = excluded.source_url,
            last_seen_at = CURRENT_TIMESTAMP
        """,
        matches,
    )
    connection.commit()
    return connection.total_changes - before_matches


def _upsert_bundles(connection, matches: list[dict[str, Any]], checksum: str) -> int:
    """Write a source's bundle, and history rows, only when its content changes."""
    from google.cloud import firestore

    by_source: dict[str, list[dict[str, Any]]] = {}
    for match in matches:
        by_source.setdefault(match["source_url"], []).append(match)

    written = 0
    for source_url, rows in by_source.items():
        document = connection.collection(bundles.COLLECTION).document(
            bundles.document_id(source_url)
        )
        existing = document.get()
        previous = existing.to_dict() if existing.exists else None
        payload = bundles.pack(rows)
        if previous and previous.get("checksum") == checksum and previous.get("rows_gzip") == payload:
            continue

        if previous:
            old = {
                tuple(row.get(field) for field in bundles.ROW_FIELDS)
                for row in bundles.unpack(previous)
            }
            changed = [
                row for row in rows
                if tuple(row.get(field) for field in bundles.ROW_FIELDS) not in old
            ]
        else:
            # First bundle for this source. If this exact content was already
            # ingested by an earlier release, its history rows already exist.
            snapshot = connection.collection("source_snapshots").document(
                bundles.document_id(source_url)
            ).get()
            already = snapshot.exists and (snapshot.to_dict() or {}).get("checksum") == checksum
            changed = [] if already else rows

        for offset in range(0, len(changed), 400):
            batch = connection.batch()
            for row in changed[offset:offset + 400]:
                observation = {**row, "source_checksum": checksum}
                observation_id = _match_observation_id(observation)
                observation["observation_id"] = observation_id
                observation["observed_at"] = firestore.SERVER_TIMESTAMP
                batch.set(
                    connection.collection("match_observations").document(observation_id),
                    observation,
                )
            batch.commit()

        document.set({
            "source_url": source_url,
            "checksum": checksum,
            "row_count": len(rows),
            "rows_gzip": payload,
            "updated_at": firestore.SERVER_TIMESTAMP,
        })
        written += len(changed)
    return written


def _firestore_rows(connection) -> list[dict[str, Any]]:
    """Read bundles; fall back to stored observations only for unbundled sources."""
    rows: list[dict[str, Any]] = []
    bundled: set[str] = set()
    for document in connection.collection(bundles.COLLECTION).stream():
        data = document.to_dict()
        bundled.add(data.get("source_url"))
        rows.extend(bundles.unpack(data))

    if not bundled:  # nothing migrated yet: read the previous layout once
        observations = _latest_source_observations([
            item.to_dict()
            for item in connection.collection("match_observations").stream()
        ])
        seen = {_source_fixture_key(row) for row in observations}
        return observations + [
            item.to_dict()
            for item in connection.collection("matches").stream()
            if _source_fixture_key(item.to_dict()) not in seen
        ]

    for snapshot in connection.collection("source_snapshots").stream():
        data = snapshot.to_dict() or {}
        url = data.get("source_url")
        if url and url not in bundled and data.get("status") == "ok" and data.get("row_count"):
            query = connection.collection("match_observations").where("source_url", "==", url)
            if data.get("checksum"):  # only the latest file version, not all history
                query = query.where("source_checksum", "==", data["checksum"])
            stored = [item.to_dict() for item in query.stream()]
            rows.extend(_latest_source_observations(stored))
    return rows


def count_matches(connection) -> int:
    if not isinstance(connection, sqlite3.Connection):
        return sum(
            int((document.to_dict() or {}).get("row_count", 0))
            for document in connection.collection(bundles.COLLECTION).stream()
        )

    return int(
        connection.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    )


def source_health(
    connection, *, max_age_hours: float = 72.0
) -> list[dict[str, Any]]:
    """Report last successful fetch separately from the latest attempt."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    def make_health_record(row: dict[str, Any]) -> dict[str, Any]:
        fetched_at = row.get("fetched_at")
        last_attempt_at = row.get("last_attempt_at")

        if fetched_at:
            if isinstance(fetched_at, str):
                fetched_at = datetime.fromisoformat(fetched_at)

            if fetched_at.tzinfo is not None:
                fetched_at = fetched_at.astimezone(
                    timezone.utc
                ).replace(tzinfo=None)

            age_hours = max(
                0.0, (now - fetched_at).total_seconds() / 3600
            )
        else:
            age_hours = None

        if last_attempt_at:
            if isinstance(last_attempt_at, str):
                last_attempt_at = datetime.fromisoformat(last_attempt_at)

            if last_attempt_at.tzinfo is not None:
                last_attempt_at = last_attempt_at.astimezone(
                    timezone.utc
                ).replace(tzinfo=None)

        status = row.get("status", "unknown")

        return {
            "source_url": row.get("source_url"),
            "fetched_at": fetched_at.isoformat() if fetched_at else None,
            "row_count": row.get("row_count", 0),
            "status": status,
            "age_hours": round(age_hours, 2) if age_hours is not None else None,
            "fresh": (
                status == "ok"
                and age_hours is not None
                and age_hours <= max_age_hours
            ),
            "checksum": row.get("checksum", ""),
            "last_attempt_at": (
                last_attempt_at.isoformat() if last_attempt_at else None
            ),
            "last_attempt_status": row.get(
                "last_attempt_status", status
            ),
            "last_error": row.get("last_error"),
        }

    if not isinstance(connection, sqlite3.Connection):
        results = [
            make_health_record(document.to_dict())
            for document in connection.collection("source_snapshots").stream()
        ]
        return sorted(
            results,
            key=lambda item: item["source_url"] or "",
        )

    rows = connection.execute(
        """
        SELECT source_url, checksum, fetched_at, row_count, status,
               last_attempt_at, last_attempt_status, last_error
        FROM source_snapshots
        ORDER BY source_url
        """
    ).fetchall()

    return [make_health_record(dict(row)) for row in rows]


def _source_fixture_key(row: dict[str, Any]) -> tuple[str, str, str, str, str]:
    return tuple(
        str(row.get(field) or "").strip().casefold()
        for field in (
            "source_url", "competition", "season", "home_team", "away_team",
        )
    )


def _latest_source_observations(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the latest version per source/fixture while retaining same-fetch conflicts."""
    grouped: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(_source_fixture_key(row), []).append(row)

    latest = []
    for group in grouped.values():
        def timestamp(row: dict[str, Any]) -> str:
            value = row.get("observed_at")
            return value.isoformat() if hasattr(value, "isoformat") else str(value or "")

        newest = max(timestamp(row) for row in group)
        latest.extend(row for row in group if timestamp(row) == newest)
    return latest


def load_matches(connection) -> list[dict[str, Any]]:
    """Load latest source observations; retain cross-source disagreement for quarantine."""
    fields = (
        "match_id", "competition", "season", "match_date", "kickoff_time",
        "home_team", "away_team", "home_goals", "away_goals", "source",
        "source_url", "source_checksum",
    )
    if not isinstance(connection, sqlite3.Connection):
        rows = _firestore_rows(connection)
        rows.sort(key=lambda row: (
            row.get("match_date", ""), row.get("competition", ""),
            row.get("home_team", ""), row.get("away_team", ""),
        ))
        return _prefer_primary_source(
            connection, [{key: row.get(key) for key in fields} for row in rows]
        )

    observation_rows = [
        dict(row)
        for row in connection.execute(
            """
            SELECT match_id, competition, season, match_date, kickoff_time,
                   home_team, away_team, home_goals, away_goals, source,
                   source_url, source_checksum, observed_at
            FROM match_observations
            """
        ).fetchall()
    ]
    observations = _latest_source_observations(observation_rows)
    observed_fixture_keys = {
        _source_fixture_key(row) for row in observations
    }
    legacy_rows = [
        dict(row)
        for row in connection.execute(
            """
            SELECT match_id, competition, season, match_date, kickoff_time,
                   home_team, away_team, home_goals, away_goals, source, source_url
            FROM matches
            """
        ).fetchall()
    ]
    legacy = [
        row for row in legacy_rows
        if _source_fixture_key(row) not in observed_fixture_keys
    ]
    rows = observations + legacy
    rows.sort(key=lambda row: (
        row.get("match_date", ""), row.get("competition", ""),
        row.get("home_team", ""), row.get("away_team", ""),
    ))
    return _prefer_primary_source(
        connection, [{key: row.get(key) for key in fields} for row in rows]
    )


def _prefer_primary_source(connection, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Let a fresh primary feed replace other sources for its league season.

    Two feeds rarely agree on every date and kickoff, and mixing them would
    quarantine the fixtures as conflicts.
    """
    if not any(row.get("source") == PRIMARY_SOURCE for row in rows):
        return rows
    fresh = {item["source_url"] for item in source_health(connection) if item["fresh"]}
    covered = {
        (row.get("competition"), row.get("season"))
        for row in rows
        if row.get("source") == PRIMARY_SOURCE and row.get("source_url") in fresh
    }
    return [
        row for row in rows
        if (row.get("source") == PRIMARY_SOURCE)
        == ((row.get("competition"), row.get("season")) in covered)
    ]


def save_model_evaluation(
    connection,
    match_count: int,
    report: dict[str, Any],
    governance: dict[str, Any],
) -> None:
    if not isinstance(connection, sqlite3.Connection):
        from google.cloud import firestore

        connection.collection("model_evaluations").add({
            "created_at": firestore.SERVER_TIMESTAMP,
            "match_count": match_count,
            "report": report,
            "governance": governance,
        })
        return

    connection.execute(
        """
        INSERT INTO model_evaluations(match_count, report_json, governance_json)
        VALUES (?, ?, ?)
        """,
        (
            match_count,
            json.dumps(report, separators=(",", ":"), allow_nan=False),
            json.dumps(governance, separators=(",", ":"), allow_nan=False),
        ),
    )
    connection.commit()


def latest_model_evaluation(connection) -> dict[str, Any] | None:
    if not isinstance(connection, sqlite3.Connection):
        from google.cloud import firestore

        query = (
            connection.collection("model_evaluations")
            .order_by(
                "created_at",
                direction=firestore.Query.DESCENDING,
            )
            .limit(1)
        )

        documents = list(query.stream())
        if not documents:
            return None

        document = documents[0]
        row = document.to_dict()
        created_at = row.get("created_at")

        return {
            "evaluation_id": document.id,
            "evaluated_at": created_at.isoformat() if created_at else None,
            "match_count": row.get("match_count", 0),
            "report": row.get("report", {}),
            "governance": row.get("governance", {}),
        }

    row = connection.execute(
        """
        SELECT evaluation_id, evaluated_at, match_count,
               report_json, governance_json
        FROM model_evaluations
        ORDER BY evaluation_id DESC
        LIMIT 1
        """
    ).fetchone()

    if row is None:
        return None

    return {
        "evaluation_id": row["evaluation_id"],
        "evaluated_at": row["evaluated_at"],
        "match_count": row["match_count"],
        "report": json.loads(row["report_json"]),
        "governance": json.loads(row["governance_json"]),
    }


def save_forecast_performance(connection, report: dict[str, Any]) -> None:
    """Persist the latest materialized archive-performance report."""
    payload = json.dumps(report, separators=(",", ":"), allow_nan=False)
    if not isinstance(connection, sqlite3.Connection):
        from google.cloud import firestore

        connection.collection("forecast_performance").document("latest").set({
            "generated_at": firestore.SERVER_TIMESTAMP,
            "report": report,
        })
        return

    connection.execute(
        """
        INSERT INTO forecast_performance_snapshots(generated_at, report_json)
        VALUES (?, ?)
        """,
        (datetime.now(timezone.utc).isoformat(), payload),
    )
    connection.commit()


def latest_forecast_performance(connection) -> dict[str, Any] | None:
    """Read the last scheduled performance snapshot without rescanning the archive."""
    if not isinstance(connection, sqlite3.Connection):
        document = connection.collection(
            "forecast_performance"
        ).document("latest").get()
        if not document.exists:
            return None
        row = document.to_dict() or {}
        generated_at = row.get("generated_at")
        return {
            "generated_at": (
                generated_at.isoformat()
                if hasattr(generated_at, "isoformat")
                else generated_at
            ),
            "report": row.get("report", {}),
        }

    row = connection.execute(
        """
        SELECT generated_at, report_json
        FROM forecast_performance_snapshots
        ORDER BY snapshot_id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None
    return {
        "generated_at": row["generated_at"],
        "report": json.loads(row["report_json"]),
    }
