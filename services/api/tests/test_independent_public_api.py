import sqlite3
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app import main
from app.independent_storage import (
    initialize_independent_storage,
    save_agreement_publication,
    save_high_confidence_snapshot,
    save_independent_settlement,
)


class IndependentPublicApiTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        initialize_independent_storage(self.connection)

    def tearDown(self):
        self.connection.close()

    def test_agreement_endpoint_returns_only_selected_date_publications(self):
        publication = {
            "match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea",
            "version": 1,
            "published_at": "2026-12-25T09:00:00Z",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "agreed_score": "3-1",
        }
        save_agreement_publication(self.connection, publication)
        from app.independent_storage import list_agreement_publications
        publication_id = list_agreement_publications(self.connection, "2027-01-10")[0]["publication_id"]
        save_independent_settlement(self.connection, {
            "board_type": "agreement", "snapshot_id": publication_id,
            "match_date": "2027-01-10", "version": 1,
            "settled_at": "2027-01-10T18:00:00Z", "actual_score": "3-1", "is_correct": True,
        })
        with patch.object(main, "connect", return_value=self.connection):
            result = main.independent_agreement_by_date("2027-01-10")
        self.assertEqual(result["date"], "2027-01-10")
        self.assertTrue(result["published"])
        self.assertEqual(result["items"][0]["agreed_score"], "3-1")
        self.assertEqual(result["items"][0]["settlement_status"], "correct")
        self.assertEqual(result["items"][0]["actual_score"], "3-1")

    def test_high_confidence_endpoint_is_separate(self):
        snapshot = {
            "match_id": "fixture-1",
            "model_version": "high-confidence-v1",
            "match_date": "2027-01-10",
            "created_at": "2026-12-25T09:00:00Z",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "selection": "home",
            "probability": .76,
        }
        save_high_confidence_snapshot(self.connection, snapshot)
        with patch.object(main, "connect", return_value=self.connection):
            result = main.independent_high_confidence_by_date("2027-01-10")
        self.assertTrue(result["published"])
        self.assertEqual(result["items"][0]["selection"], "home")

    def test_agreement_endpoint_returns_latest_immutable_version_per_fixture(self):
        common = {"match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea",
            "competition": "Premier League", "home_team": "Arsenal", "away_team": "Chelsea"}
        save_agreement_publication(self.connection, {**common, "version": 1,
            "published_at": "2026-12-25T09:00:00Z", "agreed_score": "2-1"})
        save_agreement_publication(self.connection, {**common, "version": 2,
            "published_at": "2026-12-25T10:00:00Z", "agreed_score": "3-1"})
        with patch.object(main, "connect", return_value=self.connection):
            result = main.independent_agreement_by_date("2027-01-10")
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["version"], 2)
        self.assertEqual(result["items"][0]["agreed_score"], "3-1")

    def test_high_confidence_endpoint_returns_latest_model_snapshot_per_fixture(self):
        common = {"match_id": "fixture-1", "match_date": "2027-01-10",
            "competition": "Premier League", "home_team": "Arsenal", "away_team": "Chelsea",
            "selection": "home", "probability": .76}
        save_high_confidence_snapshot(self.connection, {**common, "model_version": "high-confidence-v1",
            "created_at": "2026-12-25T09:00:00Z"})
        save_high_confidence_snapshot(self.connection, {**common, "model_version": "high-confidence-v2",
            "created_at": "2026-12-25T10:00:00Z"})
        with patch.object(main, "connect", return_value=self.connection):
            result = main.independent_high_confidence_by_date("2027-01-10")
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["model_version"], "high-confidence-v2")

    def test_date_validation_rejects_invalid_dates(self):
        with self.assertRaises(HTTPException) as raised:
            main.independent_agreement_by_date("2027-02-30")
        self.assertEqual(raised.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
