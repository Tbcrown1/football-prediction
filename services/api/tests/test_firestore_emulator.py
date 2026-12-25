
import os
import unittest
from uuid import uuid4

from app.storage import (
    connect,
    count_matches,
    latest_forecast_performance,
    latest_model_evaluation,
    load_matches,
    save_forecast_performance,
    save_model_evaluation,
    save_source_snapshot,
    source_health,
    upsert_matches,
)


EMULATOR_HOST = "127.0.0.1:8080"
DEMO_PROJECT = "demo-football-prediction"

SAFE_EMULATOR_CONFIGURATION = (
    os.environ.get("FOOTBALL_STORAGE_BACKEND") == "firestore"
    and os.environ.get("GOOGLE_CLOUD_PROJECT") == DEMO_PROJECT
    and os.environ.get("FIRESTORE_EMULATOR_HOST") == EMULATOR_HOST
    and os.environ.get("FIRESTORE_DATABASE_ID", "(default)") == "(default)"
)


@unittest.skipUnless(
    SAFE_EMULATOR_CONFIGURATION,
    "Requires the explicitly configured local demo Firestore emulator.",
)
class FirestoreEmulatorIntegrationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # Fail closed: never permit this test to connect to a real project.
        if not SAFE_EMULATOR_CONFIGURATION:
            raise RuntimeError("Unsafe Firestore emulator configuration.")

        cls.db = connect()

    def test_independent_prediction_storage_isolated_and_append_only(self):
        from app.independent_storage import (
            initialize_independent_storage, list_agreement_observations,
            list_agreement_publications, list_high_confidence_snapshots,
            save_agreement_observations, save_agreement_publication,
            save_high_confidence_snapshot, save_independent_settlement,
            list_independent_settlements,
        )
        initialize_independent_storage(self.db)
        unique = uuid4().hex
        observation = {
            "provider_id": "emulator-provider",
            "provider_prediction_id": f"prediction-{unique}",
            "competition": "Emulator Test League",
            "match_date": "2027-01-10",
            "kickoff_time": "2027-01-10T17:30:00+00:00",
            "home_team": "Emulator Alpha",
            "away_team": "Emulator Beta",
            "predicted_score": "3-1",
            "observed_at": "2026-12-25T09:00:00+00:00",
            "provider_updated_at": "2026-12-25",
        }
        self.assertEqual(save_agreement_observations(self.db, [observation]), 1)
        self.assertEqual(save_agreement_observations(self.db, [observation]), 0)
        self.assertEqual(len(list_agreement_observations(self.db, "2027-01-10")), 1)

        publication = {
            "match_date": "2027-01-10",
            "fixture_key": f"emulator test league|2027-01-10|emulator alpha|emulator beta|{unique}",
            "version": 1,
            "published_at": "2026-12-25T09:00:00+00:00",
            "agreed_score": "3-1",
        }
        self.assertTrue(save_agreement_publication(self.db, publication))
        self.assertFalse(save_agreement_publication(self.db, publication))
        self.assertEqual(len(list_agreement_publications(self.db, "2027-01-10")), 1)

        snapshot = {
            "match_id": f"match-{unique}",
            "model_version": "high-confidence-emulator-v1",
            "match_date": "2027-01-10",
            "created_at": "2026-12-25T09:00:00+00:00",
            "selection": "home",
            "probability": 0.76,
        }
        self.assertTrue(save_high_confidence_snapshot(self.db, snapshot))
        self.assertFalse(save_high_confidence_snapshot(self.db, snapshot))
        self.assertEqual(len(list_high_confidence_snapshots(self.db, "2027-01-10")), 1)

        settlement = {
            "board_type": "agreement", "snapshot_id": f"publication-{unique}",
            "match_date": "2027-01-10", "version": 1,
            "settled_at": "2027-01-10T18:00:00+00:00", "actual_score": "3-1", "is_correct": True,
        }
        self.assertTrue(save_independent_settlement(self.db, settlement))
        self.assertFalse(save_independent_settlement(self.db, settlement))
        self.assertEqual(len(list_independent_settlements(self.db, "2027-01-10", "agreement")), 1)

    def test_firestore_storage_operations(self):
        unique = uuid4().hex
        source_url = f"https://emulator.test/{unique}/matches.json"
        match_id = f"emulator-match-{unique}"

        # 1. Successful source snapshot followed by a failed attempt.
        save_source_snapshot(
            self.db, source_url, "checksum-v1", 1
        )
        save_source_snapshot(
            self.db,
            source_url,
            "",
            0,
            status="failed",
            error="Intentional emulator integration test failure",
        )

        from hashlib import sha256

        snapshot_id = sha256(source_url.encode("utf-8")).hexdigest()
        snapshot = (
            self.db.collection("source_snapshots")
            .document(snapshot_id)
            .get()
            .to_dict()
        )

        self.assertEqual(snapshot["checksum"], "checksum-v1")
        self.assertEqual(snapshot["row_count"], 1)
        self.assertEqual(snapshot["status"], "ok")
        self.assertEqual(snapshot["last_attempt_status"], "failed")
        self.assertEqual(
            snapshot["last_error"],
            "Intentional emulator integration test failure",
        )

        health = [
            item for item in source_health(self.db)
            if item["source_url"] == source_url
        ]
        self.assertEqual(len(health), 1)
        self.assertEqual(health[0]["last_attempt_status"], "failed")

        # 2. Store a fixture, repeat it, then store a corrected version.
        original = {
            "match_id": match_id,
            "competition": "Emulator Test League",
            "season": "2026",
            "match_date": "2026-08-01",
            "kickoff_time": None,
            "home_team": "Emulator Alpha",
            "away_team": "Emulator Beta",
            "home_goals": 1,
            "away_goals": 0,
            "source": "emulator-test",
            "source_url": source_url,
        }

        corrected = {
            **original,
            "home_goals": 2,
            "away_goals": 1,
        }

        before_count = count_matches(self.db)

        upsert_matches(
            self.db, [original], source_checksum="snapshot-v1"
        )
        upsert_matches(
            self.db, [original], source_checksum="snapshot-v1"
        )
        upsert_matches(
            self.db, [corrected], source_checksum="snapshot-v2"
        )

        observations = list(
            self.db.collection("match_observations")
            .where("match_id", "==", match_id)
            .stream()
        )

        self.assertEqual(len(observations), 2)

        loaded = [
            item for item in load_matches(self.db)
            if item["match_id"] == match_id
        ]

        self.assertEqual(len(loaded), 1)
        self.assertEqual(
            (loaded[0]["home_goals"], loaded[0]["away_goals"]),
            (2, 1),
        )
        self.assertEqual(loaded[0]["source_checksum"], "snapshot-v2")
        self.assertEqual(count_matches(self.db), before_count + 1)

        # 3. Save and retrieve a model evaluation.
        evaluation_report = {
            "integration_test_id": unique,
            "model": "emulator-test",
        }
        governance = {"eligible": False, "test_only": True}

        save_model_evaluation(
            self.db,
            1,
            evaluation_report,
            governance,
        )

        latest_evaluation = latest_model_evaluation(self.db)

        self.assertIsNotNone(latest_evaluation)
        self.assertEqual(
            latest_evaluation["report"]["integration_test_id"],
            unique,
        )
        self.assertEqual(latest_evaluation["match_count"], 1)
        self.assertEqual(latest_evaluation["governance"], governance)

        # 4. Save and retrieve the materialized performance snapshot.
        performance_report = {
            "integration_test_id": unique,
            "settled_forecast_count": 0,
            "test_only": True,
        }

        save_forecast_performance(self.db, performance_report)

        latest_performance = latest_forecast_performance(self.db)

        self.assertIsNotNone(latest_performance)
        self.assertEqual(
            latest_performance["report"],
            performance_report,
        )
        self.assertIsNotNone(latest_performance["generated_at"])

        # 5. Read public forecasts by fixture date through the Firestore query path.
        from app.publication import list_published_forecasts_for_match_date

        publication_id = f"emulator-publication-{unique}"
        match_date = "2026-12-29"
        self.db.collection("published_forecasts").document(publication_id).create({
            "publication_id": publication_id,
            "match_id": f"published-match-{unique}",
            "forecast_date": "2026-12-20",
            "published_at": "2026-12-20T12:00:00+00:00",
            "model": "poisson",
            "match_date": match_date,
            "competition": "Emulator Test League",
            "home_team": "Emulator Gamma",
            "away_team": "Emulator Delta",
            "forecast": {
                "home_win": 0.5,
                "draw": 0.25,
                "away_win": 0.25,
            },
        })

        published = list_published_forecasts_for_match_date(
            self.db, match_date=match_date
        )

        self.assertTrue(any(
            item["match_id"] == f"published-match-{unique}"
            for item in published
        ))


if __name__ == "__main__":
    unittest.main()
