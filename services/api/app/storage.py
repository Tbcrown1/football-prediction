"""Small SQLite persistence layer for the autonomous ingestion pipeline."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_DB = Path(os.getenv("FOOTBALL_DB_PATH", "data/football.sqlite3"))


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    return connection


def initialize(connection: sqlite3.Connection) -> None:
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
        CREATE INDEX IF NOT EXISTS idx_matches_comp_date
            ON matches(competition, match_date);
        CREATE INDEX IF NOT EXISTS idx_matches_teams_date
            ON matches(home_team, away_team, match_date);
        CREATE TABLE IF NOT EXISTS source_snapshots (
            source_url TEXT PRIMARY KEY,
            checksum TEXT NOT NULL,
            fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            row_count INTEGER NOT NULL,
            status TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS model_evaluations (
            evaluation_id INTEGER PRIMARY KEY AUTOINCREMENT,
            evaluated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            match_count INTEGER NOT NULL,
            report_json TEXT NOT NULL,
            governance_json TEXT NOT NULL
        );
        """
    )
    connection.commit()


def save_source_snapshot(
    connection: sqlite3.Connection, source_url: str, checksum: str,
    row_count: int, status: str = "ok",
) -> None:
    connection.execute(
        """
        INSERT INTO source_snapshots(source_url, checksum, row_count, status)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(source_url) DO UPDATE SET
            checksum=excluded.checksum,
            fetched_at=CURRENT_TIMESTAMP,
            row_count=excluded.row_count,
            status=excluded.status
        """,
        (source_url, checksum, row_count, status),
    )
    connection.commit()


def upsert_matches(connection: sqlite3.Connection, matches: list[dict[str, Any]]) -> int:
    if not matches:
        return 0
    before = connection.total_changes
    connection.executemany(
        """
        INSERT INTO matches(
            match_id, competition, season, match_date, kickoff_time,
            home_team, away_team, home_goals, away_goals, source, source_url
        ) VALUES (
            :match_id, :competition, :season, :match_date, :kickoff_time,
            :home_team, :away_team, :home_goals, :away_goals, :source, :source_url
        )
        ON CONFLICT(match_id) DO UPDATE SET
            kickoff_time=excluded.kickoff_time,
            home_goals=COALESCE(excluded.home_goals, matches.home_goals),
            away_goals=COALESCE(excluded.away_goals, matches.away_goals),
            source_url=excluded.source_url,
            last_seen_at=CURRENT_TIMESTAMP
        """,
        matches,
    )
    connection.commit()
    return connection.total_changes - before


def count_matches(connection: sqlite3.Connection) -> int:
    return int(connection.execute("SELECT COUNT(*) FROM matches").fetchone()[0])


def source_health(
    connection: sqlite3.Connection, *, max_age_hours: float = 72.0
) -> list[dict[str, Any]]:
    """Return per-source freshness; freshness is not the same as completeness."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = connection.execute(
        """
        SELECT source_url, checksum, fetched_at, row_count, status
        FROM source_snapshots ORDER BY source_url
        """
    ).fetchall()
    results = []
    for row in rows:
        fetched_at = datetime.fromisoformat(row["fetched_at"])
        if fetched_at.tzinfo is not None:
            fetched_at = fetched_at.astimezone(timezone.utc).replace(tzinfo=None)
        age_hours = max(0.0, (now - fetched_at).total_seconds() / 3600)
        results.append({
            "source_url": row["source_url"],
            "fetched_at": row["fetched_at"],
            "row_count": row["row_count"],
            "status": row["status"],
            "age_hours": round(age_hours, 2),
            "fresh": row["status"] == "ok" and age_hours <= max_age_hours,
            "checksum": row["checksum"],
        })
    return results



def load_matches(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT match_id, competition, season, match_date, kickoff_time,
               home_team, away_team, home_goals, away_goals
        FROM matches
        ORDER BY match_date, competition, home_team, away_team
        """
    ).fetchall()
    return [dict(row) for row in rows]


def save_model_evaluation(
    connection: sqlite3.Connection,
    match_count: int,
    report: dict[str, Any],
    governance: dict[str, Any],
) -> None:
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


def latest_model_evaluation(connection: sqlite3.Connection) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT evaluation_id, evaluated_at, match_count, report_json, governance_json
        FROM model_evaluations ORDER BY evaluation_id DESC LIMIT 1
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
