import tempfile
import unittest
from pathlib import Path

from app.storage import connect, initialize, upsert_matches, count_matches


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
            self.assertEqual(upsert_matches(connection, [base]), 0)
            settled = {**base, "home_goals": 2, "away_goals": 1}
            upsert_matches(connection, [settled])
            row = connection.execute(
                "SELECT home_goals, away_goals FROM matches WHERE match_id='match-1'"
            ).fetchone()
            self.assertEqual(tuple(row), (2, 1))
            self.assertEqual(count_matches(connection), 1)
            connection.close()


if __name__ == "__main__":
    unittest.main()
