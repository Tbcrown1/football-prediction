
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

        # 6. Store and settle an independent high-confidence publication.
        from app.independent_predictions.high_confidence_store import (
            initialize_high_confidence_store,
            save_high_confidence_publications,
            settle_high_confidence_publications,
            list_high_confidence_publications,
        )

        initialize_high_confidence_store(self.db)
        high_confidence_match_id = f"high-confidence-match-{unique}"
        high_confidence_publication_id = f"high-confidence-publication-{unique}"
        high_confidence_record = {
            "publication_id": high_confidence_publication_id,
            "match_id": high_confidence_match_id,
            "forecast_date": "2026-12-25",
            "match_date": "2026-12-26",
            "kickoff_time": "15:00",
            "competition": "Emulator Test League",
            "home_team": "Emulator Epsilon",
            "away_team": "Emulator Zeta",
            "selection": "home_win",
            "probability": 0.78,
            "supporting_models": ["dixon_coles", "poisson"],
            "model_version": "emulator-test-v1",
            "evaluation_id": f"emulator-evaluation-{unique}",
            "evaluation_at": "2026-12-24T10:00:00+00:00",
            "generated_at": "2026-12-25T08:00:00+00:00",
            "published_at": "2026-12-25T09:00:00+00:00",
            "source_provenance": {"source_url": source_url, "source_checksum": "checksum-v1"},
            "publication_status": "candidate",
        }
        self.assertEqual(
            save_high_confidence_publications(self.db, [high_confidence_record]), 1
        )
        self.assertEqual(
            save_high_confidence_publications(self.db, [high_confidence_record]), 0
        )
        settled_count = settle_high_confidence_publications(
            self.db,
            [{
                "match_id": high_confidence_match_id,
                "match_date": "2026-12-26",
                "competition": "Emulator Test League",
                "home_team": "Emulator Epsilon",
                "away_team": "Emulator Zeta",
                "home_goals": 2,
                "away_goals": 0,
            }],
        )
        self.assertEqual(settled_count, 1)
        high_confidence_board = list_high_confidence_publications(
            self.db, match_date="2026-12-26"
        )
        self.assertTrue(any(
            item["publication_id"] == high_confidence_publication_id
            and item["settlement_status"] == "correct"
            for item in high_confidence_board
        ))


if __name__ == "__main__":
    unittest.main()
