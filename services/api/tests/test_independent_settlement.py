import sqlite3
import unittest
from datetime import datetime, timezone

from app.independent_storage import (
    initialize_independent_storage,
    list_independent_settlements,
    save_agreement_publication,
    save_high_confidence_snapshot,
)
from app.jobs.settle_independent_predictions import settle_for_date


class IndependentSettlementTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        initialize_independent_storage(self.db)
        self.now = datetime(2027, 1, 10, 20, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.db.close()

    def test_settles_agreement_and_high_confidence_separately(self):
        publication = {
            "publication_id": "publication-1",
            "match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea",
            "version": 1, "published_at": "2027-01-09T10:00:00Z",
            "competition": "Premier League", "home_team": "Arsenal", "away_team": "Chelsea",
            "agreed_score": "3-1",
        }
        save_agreement_publication(self.db, publication)
        snapshot = {
            "snapshot_id": "snapshot-1", "match_id": "openfootball-1",
            "model_version": "high-confidence-v1", "match_date": "2027-01-10",
            "created_at": "2027-01-09T10:00:00Z", "selection": "home",
            "competition": "Premier League", "home_team": "Arsenal", "away_team": "Chelsea",
        }
        save_high_confidence_snapshot(self.db, snapshot)
        result = {
            "match_id": "openfootball-1", "competition": "English Premier League",
            "match_date": "2027-01-10", "home_team": "Arsenal", "away_team": "Chelsea",
            "home_goals": 3, "away_goals": 1, "source_url": "openfootball.json",
            "source_checksum": "abc",
        }
        summary = settle_for_date(self.db, "2027-01-10", [result], now=self.now)
        self.assertEqual(summary["settled"], 2)
        settlements = list_independent_settlements(self.db, "2027-01-10")
        by_board = {row["board_type"]: row for row in settlements}
        self.assertTrue(by_board["agreement"]["is_correct"])
        self.assertTrue(by_board["high_confidence"]["is_correct"])

    def test_incorrect_exact_score_and_outcome_are_red(self):
        publication = {
            "publication_id": "publication-2", "match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea",
            "version": 1, "published_at": "2027-01-09T10:00:00Z",
            "agreed_score": "3-1",
        }
        save_agreement_publication(self.db, publication)
        snapshot = {"snapshot_id": "snapshot-2", "match_id": "openfootball-2",
            "model_version": "high-confidence-v1", "match_date": "2027-01-10",
            "created_at": "2027-01-09T10:00:00Z", "selection": "away",
            "competition": "Premier League", "home_team": "Arsenal", "away_team": "Chelsea"}
        save_high_confidence_snapshot(self.db, snapshot)
        result = {"match_id": "openfootball-2", "competition": "English Premier League",
            "match_date": "2027-01-10", "home_team": "Arsenal", "away_team": "Chelsea",
            "home_goals": 2, "away_goals": 1}
        summary = settle_for_date(self.db, "2027-01-10", [result], now=self.now)
        self.assertEqual(summary["settled"], 2)
        outcomes = {row["board_type"]: row["is_correct"] for row in list_independent_settlements(self.db, "2027-01-10")}
        self.assertFalse(outcomes["agreement"])
        self.assertFalse(outcomes["high_confidence"])

    def test_dry_run_reports_without_writing_settlement_events(self):
        publication = {"publication_id": "publication-dry", "match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea", "version": 1,
            "published_at": "2027-01-09T10:00:00Z", "agreed_score": "3-1"}
        save_agreement_publication(self.db, publication)
        result = {"match_id": "m-dry", "competition": "English Premier League", "match_date": "2027-01-10",
            "home_team": "Arsenal", "away_team": "Chelsea", "home_goals": 3, "away_goals": 1}
        summary = settle_for_date(self.db, "2027-01-10", [result], now=self.now, dry_run=True)
        self.assertEqual(summary["settled"], 0)
        self.assertEqual(summary["would_settle"], 1)
        self.assertEqual(list_independent_settlements(self.db, "2027-01-10"), [])

    def test_ambiguous_fixture_is_not_settled(self):
        publication = {"publication_id": "publication-3", "match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea", "version": 1,
            "published_at": "2027-01-09T10:00:00Z", "agreed_score": "3-1"}
        save_agreement_publication(self.db, publication)
        result1 = {"match_id": "m1", "competition": "English Premier League", "match_date": "2027-01-10",
            "home_team": "Arsenal", "away_team": "Chelsea", "home_goals": 3, "away_goals": 1}
        result2 = {**result1, "match_id": "m2", "home_goals": 2, "away_goals": 1}
        summary = settle_for_date(self.db, "2027-01-10", [result1, result2], now=self.now)
        self.assertEqual(summary["settled"], 0)
        self.assertEqual(summary["pending"], 1)


if __name__ == "__main__":
    unittest.main()
