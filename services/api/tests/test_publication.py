import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.forecast_archive import (
    forecast_id, initialize_archive, list_forecast_snapshots, save_forecast_snapshots,
)
from app.publication import (
    initialize_publications, list_published_forecasts, list_published_forecasts_for_match_date, publish_eligible_forecasts,
)
from app.storage import connect, initialize
from app.time_utils import forecast_calendar_date


class ForecastPublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.connection = connect(Path(self.tmp.name) / "publication.sqlite3")
        initialize(self.connection)
        initialize_archive(self.connection)
        initialize_publications(self.connection)
        now = datetime.now(timezone.utc).isoformat()
        self.connection.execute(
            """INSERT INTO source_snapshots(
                source_url, checksum, fetched_at, row_count, status,
                last_attempt_at, last_attempt_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("https://source.example/league", "checksum", now, 10, "ok", now, "ok"),
        )
        self.connection.commit()

    def tearDown(self):
        self.connection.close()
        self.tmp.cleanup()

    def add_evaluation(self, *, eligible=True, promoted_model="poisson"):
        governance = {
            "eligible": eligible,
            "promoted_model": promoted_model,
            "reason": "Passed test governance." if eligible else "No model passed.",
        }
        self.connection.execute(
            """INSERT INTO model_evaluations(match_count, report_json, governance_json)
               VALUES (?, ?, ?)""",
            (1000, json.dumps({}), json.dumps(governance)),
        )
        self.connection.commit()

    def add_candidate(self, probabilities=None, *, source_checksum="checksum"):
        probabilities = probabilities or {
            "home_win": 0.55, "draw": 0.25, "away_win": 0.20,
            "most_likely_score": "2-1",
        }
        forecast_date = forecast_calendar_date()
        fixture_date = (date.fromisoformat(forecast_calendar_date()) + timedelta(days=2)).isoformat()
        match_id = "fixture-publication-test"
        model_version = "test-model-v1"
        record = {
            "forecast_id": forecast_id(match_id, model_version, forecast_date),
            "match_id": match_id,
            "model_version": model_version,
            "forecast_date": forecast_date,
            "kickoff_time": f"{fixture_date}T18:00:00+00:00",
            "competition": "Test League",
            "home_team": "Alpha",
            "away_team": "Beta",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "publication_status": "candidate",
            "forecast": {
                "match_date": fixture_date,
                "source_provenance": {
                    "source_url": "https://source.example/league",
                    "source_checksum": source_checksum,
                },
                "poisson": probabilities,
                "dixon_coles": {
                    "home_win": 0.4, "draw": 0.3, "away_win": 0.3,
                },
            },
        }
        save_forecast_snapshots(self.connection, [record])
        return record

    def test_legacy_hidden_record_does_not_block_a_corrected_version(self):
        self.add_evaluation()
        candidate = self.add_candidate()
        legacy_payload = {
            "match_id": candidate["match_id"],
            "forecast_date": candidate["forecast_date"],
            "model": "poisson",
            "home_team": candidate["home_team"],
            "away_team": candidate["away_team"],
        }
        self.connection.execute(
            """INSERT INTO published_forecasts(
                publication_id, match_id, forecast_date, published_at,
                model_name, evaluation_id, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                "legacy-hidden-publication",
                candidate["match_id"],
                candidate["forecast_date"],
                datetime.now(timezone.utc).isoformat(),
                "poisson",
                "legacy-evaluation",
                json.dumps(legacy_payload),
            ),
        )
        self.connection.commit()

        result = publish_eligible_forecasts(self.connection)
        visible = list_published_forecasts(
            self.connection, forecast_date=candidate["forecast_date"]
        )
        stored_count = self.connection.execute(
            "SELECT COUNT(*) FROM published_forecasts WHERE match_id = ? AND forecast_date = ?",
            (candidate["match_id"], candidate["forecast_date"]),
        ).fetchone()[0]

        self.assertEqual(result["published_count"], 1)
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]["match_date"], candidate["forecast"]["match_date"])
        self.assertEqual(stored_count, 2)

    def test_migrates_legacy_unique_match_date_constraint_without_losing_rows(self):
        self.connection.execute("DROP INDEX IF EXISTS idx_published_forecasts_date")
        self.connection.execute("DROP TABLE published_forecasts")
        self.connection.execute(
            """CREATE TABLE published_forecasts (
                publication_id TEXT PRIMARY KEY,
                match_id TEXT NOT NULL,
                forecast_date TEXT NOT NULL,
                published_at TEXT NOT NULL,
                model_name TEXT NOT NULL,
                evaluation_id TEXT,
                payload_json TEXT NOT NULL,
                UNIQUE(match_id, forecast_date)
            )"""
        )
        self.connection.execute(
            """INSERT INTO published_forecasts(
                publication_id, match_id, forecast_date, published_at,
                model_name, evaluation_id, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                "legacy-row",
                "legacy-match",
                forecast_calendar_date(),
                datetime.now(timezone.utc).isoformat(),
                "poisson",
                "legacy-evaluation",
                json.dumps({"legacy": True}),
            ),
        )
        self.connection.commit()

        initialize_publications(self.connection)

        self.connection.execute(
            """INSERT INTO published_forecasts(
                publication_id, match_id, forecast_date, published_at,
                model_name, evaluation_id, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                "corrected-row",
                "legacy-match",
                forecast_calendar_date(),
                datetime.now(timezone.utc).isoformat(),
                "poisson",
                "new-evaluation",
                json.dumps({"corrected": True}),
            ),
        )
        self.connection.commit()
        rows = self.connection.execute(
            "SELECT payload_json FROM published_forecasts WHERE match_id = ?",
            ("legacy-match",),
        ).fetchall()

        self.assertEqual(len(rows), 2)
        self.assertEqual(
            {json.loads(row["payload_json"]).get("legacy", False) for row in rows},
            {True, False},
        )

    def test_publishes_only_promoted_model_and_preserves_candidate_archive(self):
        self.add_evaluation()
        candidate = self.add_candidate()
        result = publish_eligible_forecasts(self.connection)
        self.assertTrue(result["published"])
        self.assertEqual(result["published_count"], 1)
        published = list_published_forecasts(
            self.connection, forecast_date=candidate["forecast_date"]
        )
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0]["model"], "poisson")
        self.assertEqual(published[0]["match_date"], candidate["forecast"]["match_date"])
        self.assertEqual(published[0]["forecast"]["home_win"], 0.55)
        self.assertNotIn("dixon_coles", published[0]["forecast"])
        archived = list_forecast_snapshots(self.connection)
        self.assertEqual(archived[0]["publication_status"], "candidate")
        self.assertEqual(archived[0]["forecast"]["poisson"]["home_win"], 0.55)

    def test_excludes_all_fixtures_when_a_team_appears_twice_same_competition_date(self):
        self.add_evaluation()
        first = self.add_candidate()
        second = dict(first)
        second.update({
            "match_id": "fixture-publication-conflict",
            "forecast_id": forecast_id(
                "fixture-publication-conflict", first["model_version"], first["forecast_date"]
            ),
            "home_team": "Gamma",
            "away_team": "Alpha",
        })
        save_forecast_snapshots(self.connection, [second])
        result = publish_eligible_forecasts(self.connection)
        self.assertFalse(result["published"])
        self.assertEqual(result["published_count"], 0)
        self.assertEqual(result["excluded_conflicting_fixture_count"], 2)
        self.assertEqual(list_published_forecasts(
            self.connection, forecast_date=first["forecast_date"]
        ), [])

    def test_does_not_publish_when_governance_gate_fails(self):
        self.add_evaluation(eligible=False, promoted_model=None)
        self.add_candidate()
        result = publish_eligible_forecasts(self.connection)
        self.assertFalse(result["published"])
        self.assertEqual(result["published_count"], 0)
        self.assertEqual(list_published_forecasts(
            self.connection, forecast_date=forecast_calendar_date()
        ), [])

    def test_allows_a_fresh_fixture_source_when_another_source_is_stale(self):
        self.add_evaluation()
        self.add_candidate()
        now = datetime.now(timezone.utc).isoformat()
        self.connection.execute(
            """INSERT INTO source_snapshots(
                source_url, checksum, fetched_at, row_count, status,
                last_attempt_at, last_attempt_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("https://source.example/stale", "", now, 0, "failed", now, "failed"),
        )
        self.connection.commit()

        result = publish_eligible_forecasts(self.connection)

        self.assertTrue(result["published"])
        self.assertEqual(result["published_count"], 1)

    def test_blocks_candidate_with_outdated_source_checksum(self):
        self.add_evaluation()
        self.add_candidate(source_checksum="outdated-checksum")

        result = publish_eligible_forecasts(self.connection)

        self.assertFalse(result["published"])
        self.assertEqual(result["candidate_archive_count"], 1)
        self.assertEqual(result["target_date_candidate_count"], 1)
        self.assertEqual(result["source_provenance_rejected_count"], 1)
        self.assertEqual(result["candidate_count"], 0)

    def test_blocks_publication_when_no_source_is_fresh(self):
        self.add_evaluation()
        candidate = self.add_candidate()
        self.connection.execute(
            "UPDATE source_snapshots SET status = 'failed' WHERE source_url = ?",
            ("https://source.example/league",),
        )
        self.connection.commit()

        result = publish_eligible_forecasts(self.connection)

        self.assertFalse(result["published"])
        self.assertIn("no factual data source", result["reason"].lower())
        self.assertEqual(
            list_published_forecasts(self.connection, forecast_date=candidate["forecast_date"]),
            [],
        )

    def test_does_not_publish_invalid_probability_vector(self):
        self.add_evaluation()
        self.add_candidate({
            "home_win": 0.7, "draw": 0.2, "away_win": 0.2,
        })
        result = publish_eligible_forecasts(self.connection)
        self.assertFalse(result["published"])
        self.assertEqual(result["published_count"], 0)


    def test_publishes_ten_from_a_larger_safe_candidate_pool(self):
        self.add_evaluation()
        forecast_date = forecast_calendar_date()
        fixture_date = (date.fromisoformat(forecast_calendar_date()) + timedelta(days=2)).isoformat()
        records = []
        for index in range(12):
            match_id = f"fixture-publication-pool-{index}"
            model_version = "test-model-v1"
            records.append({
                "forecast_id": forecast_id(match_id, model_version, forecast_date),
                "match_id": match_id,
                "model_version": model_version,
                "forecast_date": forecast_date,
                "kickoff_time": f"{fixture_date}T18:00:00+00:00",
                "competition": "Test League",
                "home_team": f"Alpha {index}",
                "away_team": f"Beta {index}",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "publication_status": "candidate",
                "forecast": {
                    "match_date": fixture_date,
                    "source_provenance": {
                        "source_url": "https://source.example/league",
                        "source_checksum": "checksum",
                    },
                    "poisson": {
                        "home_win": 0.55, "draw": 0.25, "away_win": 0.20,
                        "most_likely_score": "2-1",
                    },
                },
            })
        save_forecast_snapshots(self.connection, records)

        result = publish_eligible_forecasts(self.connection)

        self.assertTrue(result["published"])
        self.assertEqual(result["candidate_count"], 12)
        self.assertEqual(result["selected_count"], 10)
        self.assertEqual(result["publication_target_count"], 10)
        self.assertEqual(result["published_count"], 10)
        self.assertEqual(
            len(list_published_forecasts(self.connection, forecast_date=forecast_date)),
            10,
        )

    def test_repeat_publication_reports_existing_count_without_duplicate_writes(self):
        self.add_evaluation()
        forecast_date = forecast_calendar_date()
        fixture_date = (date.fromisoformat(forecast_calendar_date()) + timedelta(days=2)).isoformat()
        records = []
        for index in range(10):
            match_id = f"fixture-publication-repeat-{index}"
            model_version = "test-model-v1"
            records.append({
                "forecast_id": forecast_id(match_id, model_version, forecast_date),
                "match_id": match_id,
                "model_version": model_version,
                "forecast_date": forecast_date,
                "kickoff_time": f"{fixture_date}T18:00:00+00:00",
                "competition": "Repeat League",
                "home_team": f"Home {index}",
                "away_team": f"Away {index}",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "publication_status": "candidate",
                "forecast": {
                    "match_date": fixture_date,
                    "source_provenance": {
                        "source_url": "https://source.example/league",
                        "source_checksum": "checksum",
                    },
                    "poisson": {"home_win": 0.5, "draw": 0.3, "away_win": 0.2},
                },
            })
        save_forecast_snapshots(self.connection, records)

        first = publish_eligible_forecasts(self.connection)
        second = publish_eligible_forecasts(self.connection)

        self.assertEqual(first["published_count"], 10)
        self.assertEqual(first["newly_published_count"], 10)
        self.assertEqual(second["published_count"], 10)
        self.assertEqual(second["newly_published_count"], 0)
        self.assertEqual(
            len(list_published_forecasts(self.connection, forecast_date=forecast_date)),
            10,
        )


    def test_publishes_fewer_than_ten_only_when_fewer_than_ten_are_eligible(self):
        self.add_evaluation()
        candidate = self.add_candidate()
        result = publish_eligible_forecasts(self.connection)

        self.assertTrue(result["published"])
        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["selected_count"], 1)
        self.assertEqual(result["published_count"], 1)
        self.assertEqual(
            len(list_published_forecasts(self.connection, forecast_date=candidate["forecast_date"])),
            1,
        )


    def test_lists_latest_safe_publication_by_match_date(self):
        self.add_evaluation()
        candidate = self.add_candidate()
        publish_eligible_forecasts(self.connection)
        match_date = candidate["forecast"]["match_date"]

        results = list_published_forecasts_for_match_date(
            self.connection, match_date=match_date
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["match_id"], candidate["match_id"])
        self.assertEqual(results[0]["match_date"], match_date)

    def test_match_date_lookup_returns_empty_for_an_unpublished_date(self):
        results = list_published_forecasts_for_match_date(
            self.connection, match_date="2099-01-01"
        )
        self.assertEqual(results, [])

if __name__ == "__main__":
    unittest.main()
