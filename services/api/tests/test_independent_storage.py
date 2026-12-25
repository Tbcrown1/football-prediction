import sqlite3
import unittest

from datetime import datetime, timezone

from app.jobs.settle_independent_predictions import settle_for_date
from app.independent_storage import (
    initialize_independent_storage,
    list_agreement_observations,
    list_agreement_publications,
    list_high_confidence_snapshots,
    save_agreement_observations,
    save_agreement_publication,
    save_high_confidence_snapshot,
    save_independent_settlement,
    list_independent_settlements,
)


class IndependentStorageTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        initialize_independent_storage(self.connection)
        self.observation = {
            "provider_id": "exactscore_ai",
            "provider_prediction_id": "prediction-123",
            "competition": "Premier League",
            "match_date": "2027-01-10",
            "kickoff_time": "2027-01-10T17:30:00Z",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "predicted_score": "3-1",
            "observed_at": "2026-12-25T09:00:00+00:00",
            "provider_updated_at": "2026-12-25",
        }

    def tearDown(self):
        self.connection.close()

    def test_observations_are_append_only_and_idempotent(self):
        self.assertEqual(save_agreement_observations(self.connection, [self.observation]), 1)
        self.assertEqual(save_agreement_observations(self.connection, [self.observation]), 0)
        self.assertEqual(len(list_agreement_observations(self.connection, "2027-01-10")), 1)

    def test_publications_preserve_versions_without_overwrite(self):
        first = {"match_date": "2027-01-10", "fixture_key": "premier league|2027-01-10|arsenal|chelsea",
                 "version": 1, "published_at": "2026-12-25T09:00:00Z", "agreed_score": "3-1"}
        second = {**first, "version": 2, "published_at": "2026-12-25T10:00:00Z", "agreed_score": "2-1"}
        self.assertTrue(save_agreement_publication(self.connection, first))
        self.assertFalse(save_agreement_publication(self.connection, first))
        self.assertTrue(save_agreement_publication(self.connection, second))
        rows = list_agreement_publications(self.connection, "2027-01-10")
        self.assertEqual({row["agreed_score"] for row in rows}, {"3-1", "2-1"})

    def test_high_confidence_snapshots_are_separate_and_immutable(self):
        snapshot = {"match_id": "fixture-1", "model_version": "high-confidence-v1",
                    "match_date": "2027-01-10", "created_at": "2026-12-25T09:00:00Z",
                    "selection": "home", "probability": .76}
        self.assertTrue(save_high_confidence_snapshot(self.connection, snapshot))
        self.assertFalse(save_high_confidence_snapshot(self.connection, snapshot))
        rows = list_high_confidence_snapshots(self.connection, "2027-01-10")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["selection"], "home")

    def test_settlements_are_separate_append_only_events(self):
        settlement = {"board_type": "agreement", "snapshot_id": "publication-1",
            "match_date": "2027-01-10", "version": 1, "settled_at": "2027-01-10T18:00:00Z",
            "actual_score": "3-1", "is_correct": True}
        self.assertTrue(save_independent_settlement(self.connection, settlement))
        self.assertFalse(save_independent_settlement(self.connection, settlement))
        corrected = {**settlement, "version": 2, "actual_score": "2-1", "is_correct": False}
        self.assertTrue(save_independent_settlement(self.connection, corrected))
        rows = list_independent_settlements(self.connection, "2027-01-10", "agreement")
        self.assertEqual(len(rows), 2)

    def test_high_confidence_settlement_requires_matching_fixture_identity(self):
        snapshot = {
            "match_id": "fixture-identity-check",
            "model_version": "high-confidence-v1",
            "match_date": "2027-01-10",
            "created_at": "2027-01-10T08:00:00Z",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "selection": "home",
            "probability": .75,
        }
        self.assertTrue(save_high_confidence_snapshot(self.connection, snapshot))
        mismatched_result = {
            "match_id": "fixture-identity-check",
            "match_date": "2027-01-10",
            "competition": "Premier League",
            "home_team": "Liverpool",
            "away_team": "Chelsea",
            "home_goals": 2,
            "away_goals": 0,
        }
        result = settle_for_date(
            self.connection,
            "2027-01-10",
            [mismatched_result],
            now=datetime(2027, 1, 10, 20, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(result["settled"], 0)
        self.assertEqual(result["pending"], 1)
        self.assertEqual(
            list_independent_settlements(self.connection, "2027-01-10", "high_confidence"),
            [],
        )

    def test_withdrawn_latest_agreement_is_hidden_but_prior_publication_can_be_settled(self):
        from app.independent_storage import save_agreement_publication
        from app.jobs.settle_independent_predictions import settle_for_date
        from datetime import datetime, timezone

        first = {
            "match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea",
            "version": 1,
            "published_at": "2027-01-09T10:00:00Z",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff_time": "2027-01-10T17:30:00Z",
            "agreed_score": "3-1",
            "publication_status": "published",
        }
        withdrawn = {
            **first,
            "version": 2,
            "published_at": "2027-01-10T12:00:00Z",
            "publication_status": "withdrawn",
            "withdrawal_reason": "provider disagreement",
        }
        self.assertTrue(save_agreement_publication(self.connection, first))
        self.assertTrue(save_agreement_publication(self.connection, withdrawn))
        results = [{
            "match_id": "result-match",
            "match_date": "2027-01-10",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_goals": 3,
            "away_goals": 1,
        }]
        settled = settle_for_date(
            self.connection, "2027-01-10", results,
            now=datetime(2027, 1, 10, 20, 0, tzinfo=timezone.utc),
        )
        # The agreement publisher's canonical match ID differs from the OpenFootball
        # result ID in this test, so the fixture-key settlement path remains the source.
        self.assertEqual(settled["settled"], 1)
        settlement_rows = list_independent_settlements(
            self.connection, "2027-01-10", "agreement"
        )
        self.assertEqual(len(settlement_rows), 1)
        self.assertTrue(settlement_rows[0]["is_correct"])

    def test_public_agreement_endpoint_hides_withdrawn_latest_version(self):
        from unittest.mock import patch
        import app.main as main

        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        initialize_independent_storage(connection)
        base = {
            "match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea",
            "version": 1,
            "published_at": "2027-01-09T10:00:00Z",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff_time": "2027-01-10T17:30:00Z",
            "agreed_score": "3-1",
            "publication_status": "published",
        }
        save_agreement_publication(connection, base)
        save_agreement_publication(connection, {
            **base, "version": 2, "published_at": "2027-01-10T12:00:00Z",
            "publication_status": "withdrawn",
        })
        try:
            with patch("app.main.connect", return_value=connection):
                response = main.independent_agreement_by_date("2027-01-10")
            self.assertEqual(response["items"], [])
            self.assertFalse(response["published"])
        finally:
            connection.close()

    def test_public_independent_endpoints_expose_only_display_fields(self):
        from unittest.mock import patch
        import app.main as main

        agreement_db = sqlite3.connect(":memory:")
        agreement_db.row_factory = sqlite3.Row
        initialize_independent_storage(agreement_db)
        publication = {
            "match_date": "2027-01-10",
            "fixture_key": "premier league|2027-01-10|arsenal|chelsea",
            "version": 1,
            "published_at": "2027-01-09T10:00:00Z",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff_time": "2027-01-10T17:30:00Z",
            "agreed_score": "3-1",
            "publication_status": "published",
            "providers": [{
                "provider_id": "api_dados",
                "provider_prediction_id": "private-prediction-id",
                "provider_fixture_id": "private-fixture-id",
                "predicted_score": "3-1",
                "source_url": "https://private-source.test",
                "attribution_url": "https://public-provider.test",
            }],
        }
        save_agreement_publication(agreement_db, publication)
        try:
            with patch("app.main.connect", return_value=agreement_db):
                agreement_response = main.independent_agreement_by_date("2027-01-10")
            provider = agreement_response["items"][0]["providers"][0]
            self.assertEqual(
                set(provider),
                {"provider_id", "predicted_score", "attribution_url"},
            )
            self.assertNotIn("fixture_key", agreement_response["items"][0])
        finally:
            agreement_db.close()

        confidence_db = sqlite3.connect(":memory:")
        confidence_db.row_factory = sqlite3.Row
        initialize_independent_storage(confidence_db)
        save_high_confidence_snapshot(confidence_db, {
            "match_id": "fixture-private-id",
            "model_version": "high-confidence-v1",
            "match_date": "2027-01-10",
            "created_at": "2027-01-09T10:00:00Z",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff_time": "2027-01-10T17:30:00Z",
            "selection": "home",
            "probability": .76,
            "agreeing_models": ["poisson", "elo", "ml_logistic"],
            "model_probabilities": {"poisson": {"home": .8}},
            "calibration_evidence": {"private": "diagnostics"},
            "source_checksum": "private-checksum",
        })
        try:
            with patch("app.main.connect", return_value=confidence_db):
                confidence_response = main.independent_high_confidence_by_date("2027-01-10")
            item = confidence_response["items"][0]
            self.assertEqual(item["selection"], "home")
            self.assertNotIn("model_probabilities", item)
            self.assertNotIn("calibration_evidence", item)
            self.assertNotIn("source_checksum", item)
        finally:
            confidence_db.close()

    def test_rejects_invalid_provider_provenance(self):
        invalid = {**self.observation, "provider_prediction_id": ""}
        with self.assertRaises(ValueError):
            save_agreement_observations(self.connection, [invalid])


if __name__ == "__main__":
    unittest.main()
