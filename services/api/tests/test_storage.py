import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from app.storage import (
    connect,
    count_matches,
    initialize,
    latest_forecast_performance,
    load_matches,
    save_forecast_performance,
    save_source_snapshot,
    source_health,
    upsert_matches,
)


class StorageTests(unittest.TestCase):
    def test_upsert_is_idempotent_and_fills_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            connection = connect(Path(tmp) / "test.sqlite3")
            initialize(connection)
            base = {
                "match_id": "match-1", "competition": "League", "season": "2025-26",
                "match_date": "2025-08-01", "kickoff_time": None,
                "home_team": "Alpha", "away_team": "Beta",
                "home_goals": None, "away_goals": None,
                "source": "openfootball", "source_url": "https://example.test/data",
            }
            self.assertEqual(upsert_matches(connection, [base]), 1)
            self.assertEqual(upsert_matches(connection, [base]), 1)
            settled = {**base, "home_goals": 2, "away_goals": 1}
            upsert_matches(connection, [settled])
            row = connection.execute(
                "SELECT home_goals, away_goals FROM matches WHERE match_id='match-1'"
            ).fetchone()
            self.assertEqual(tuple(row), (2, 1))
            self.assertEqual(count_matches(connection), 1)
            save_source_snapshot(connection, "https://example.test/data", "abc123", 1)
            health = source_health(connection)
            self.assertEqual(len(health), 1)
            self.assertTrue(health[0]["fresh"])
            self.assertEqual(health[0]["status"], "ok")
            connection.close()


    def test_loaded_match_keeps_source_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            connection = connect(Path(tmp) / "provenance.sqlite3")
            initialize(connection)
            row = {
                "match_id": "match-source", "competition": "League", "season": "2025-26",
                "match_date": "2025-08-01", "kickoff_time": "15:00",
                "home_team": "Alpha", "away_team": "Beta",
                "home_goals": None, "away_goals": None,
                "source": "openfootball", "source_url": "https://example.test/source.json",
            }
            upsert_matches(connection, [row])
            loaded = load_matches(connection)
            self.assertEqual(loaded[0]["source"], "openfootball")
            self.assertEqual(loaded[0]["source_url"], row["source_url"])
            connection.close()


    def test_explicit_sqlite_path_overrides_firestore_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            database_path = Path(tmp) / "isolated.sqlite3"
            with patch.dict(
                os.environ,
                {
                    "FOOTBALL_STORAGE_BACKEND": "firestore",
                    "GOOGLE_CLOUD_PROJECT": "production-project-must-not-be-used",
                },
            ):
                with patch("google.cloud.firestore.Client") as firestore_client:
                    connection = connect(database_path)
                    try:
                        self.assertIsInstance(connection, sqlite3.Connection)
                        self.assertTrue(database_path.exists())
                        firestore_client.assert_not_called()
                    finally:
                        connection.close()

    def test_firestore_database_id_can_target_a_restore_database(self):
        with patch.dict(
            os.environ,
            {
                "FOOTBALL_STORAGE_BACKEND": "firestore",
                "GOOGLE_CLOUD_PROJECT": "football-test-project",
                "FIRESTORE_DATABASE_ID": "restore-verification",
            },
        ):
            with patch("google.cloud.firestore.Client") as firestore_client:
                connection = connect()
                firestore_client.assert_called_once_with(
                    project="football-test-project",
                    database="restore-verification",
                )
                self.assertIs(connection, firestore_client.return_value)

    def test_latest_forecast_performance_snapshot_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            connection = connect(Path(tmp) / "performance.sqlite3")
            initialize(connection)
            self.assertIsNone(latest_forecast_performance(connection))

            first = {"evaluated": True, "settled_forecast_count": 3}
            second = {"evaluated": True, "settled_forecast_count": 5}
            save_forecast_performance(connection, first)
            save_forecast_performance(connection, second)

            latest = latest_forecast_performance(connection)
            self.assertEqual(latest["report"], second)
            self.assertIsNotNone(latest["generated_at"])
            connection.close()

    def test_forecast_performance_snapshot_rejects_non_finite_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            connection = connect(Path(tmp) / "invalid-performance.sqlite3")
            initialize(connection)
            with self.assertRaises(ValueError):
                save_forecast_performance(
                    connection,
                    {"metric": float("nan")},
                )
            connection.close()

    def test_conflicting_source_versions_are_preserved_as_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            connection = connect(Path(tmp) / "observations.sqlite3")
            initialize(connection)
            original = {
                "match_id": "same-fixture",
                "competition": "League",
                "season": "2025-26",
                "match_date": "2025-08-01",
                "kickoff_time": None,
                "home_team": "Alpha",
                "away_team": "Beta",
                "home_goals": 1,
                "away_goals": 0,
                "source": "openfootball",
                "source_url": "https://example.test/data",
            }
            corrected = {**original, "home_goals": 2}

            upsert_matches(connection, [original], source_checksum="snapshot-v1")
            upsert_matches(connection, [corrected], source_checksum="snapshot-v2")

            observations = load_matches(connection)
            self.assertEqual(len(observations), 1)
            self.assertEqual(
                (observations[0]["home_goals"], observations[0]["away_goals"]),
                (2, 0),
            )
            self.assertEqual(observations[0]["source_checksum"], "snapshot-v2")
            preserved_versions = connection.execute(
                "SELECT COUNT(*) FROM match_observations WHERE match_id='same-fixture'"
            ).fetchone()[0]
            self.assertEqual(preserved_versions, 2)
            self.assertEqual(count_matches(connection), 1)
            connection.close()


if __name__ == "__main__":
    unittest.main()
