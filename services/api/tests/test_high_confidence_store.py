import json
import math
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from app.independent_predictions.high_confidence_store import (
    initialize_high_confidence_store,
    list_high_confidence_publications,
    save_high_confidence_publications,
    settle_high_confidence_publications,
)
from app.storage import connect, initialize


class HighConfidenceStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.connection = connect(Path(self.tmp.name) / "high-confidence.sqlite3")
        initialize(self.connection)
        initialize_high_confidence_store(self.connection)

    def tearDown(self):
        self.connection.close()
        self.tmp.cleanup()

    def record(self):
        return {
            "publication_id": "high-confidence-publication-1",
            "match_id": "fixture-high-confidence-1",
            "forecast_date": "2026-12-25",
            "match_date": "2026-12-26",
            "kickoff_time": "15:00",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "selection": "home_win",
            "probability": 0.78,
            "supporting_models": ["dixon_coles", "poisson"],
            "model_version": "model-v1",
            "evaluation_id": "evaluation-1",
            "evaluation_at": "2026-12-24T10:00:00+00:00",
            "generated_at": "2026-12-25T08:00:00+00:00",
            "published_at": "2026-12-25T09:00:00+00:00",
            "source_provenance": {
                "source_url": "https://openfootball.test/epl.json",
                "source_checksum": "checksum",
            },
            "publication_status": "candidate",
        }

    def result(self, home=2, away=0):
        return {
            "match_id": "fixture-high-confidence-1",
            "match_date": "2026-12-26",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_goals": home,
            "away_goals": away,
        }

    def test_publication_is_append_only_and_idempotent(self):
        record = self.record()
        self.assertEqual(save_high_confidence_publications(self.connection, [record]), 1)
        changed = self.record()
        changed["probability"] = 0.99
        self.assertEqual(save_high_confidence_publications(self.connection, [changed]), 0)
        board = list_high_confidence_publications(
            self.connection, match_date="2026-12-26"
        )
        self.assertEqual(len(board), 1)
        self.assertEqual(board[0]["probability"], 0.78)
        self.assertEqual(board[0]["settlement_status"], "pending")

    def test_trusted_final_result_is_appended_as_green_exact_market_settlement(self):
        save_high_confidence_publications(self.connection, [self.record()])
        now = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)
        self.assertEqual(
            settle_high_confidence_publications(
                self.connection, [self.result()], now=now
            ),
            1,
        )
        self.assertEqual(
            settle_high_confidence_publications(
                self.connection, [self.result()], now=now
            ),
            0,
        )
        board = list_high_confidence_publications(
            self.connection, match_date="2026-12-26"
        )
        self.assertEqual(board[0]["settlement_status"], "correct")
        self.assertEqual(board[0]["actual_home_goals"], 2)
        self.assertEqual(board[0]["actual_away_goals"], 0)

    def test_incorrect_outcome_is_red_and_fixture_mismatch_is_not_settled(self):
        save_high_confidence_publications(self.connection, [self.record()])
        wrong_identity = {**self.result(home=0, away=1), "home_team": "Different Team"}
        self.assertEqual(
            settle_high_confidence_publications(self.connection, [wrong_identity]),
            0,
        )
        self.assertEqual(
            settle_high_confidence_publications(self.connection, [self.result(home=0, away=1)]),
            1,
        )
        board = list_high_confidence_publications(
            self.connection, match_date="2026-12-26"
        )
        self.assertEqual(board[0]["settlement_status"], "incorrect")

    def test_non_finite_probability_is_rejected_before_write(self):
        record = self.record()
        record["probability"] = float("nan")
        with self.assertRaises(ValueError):
            save_high_confidence_publications(self.connection, [record])
        self.assertEqual(
            list_high_confidence_publications(
                self.connection, match_date="2026-12-26"
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
