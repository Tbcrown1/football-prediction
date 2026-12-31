import json
import tempfile
import unittest
from pathlib import Path

from app.forecast_archive import (
    forecast_id, initialize_archive, save_forecast_snapshots,
    list_forecast_snapshots, settled_forecast_performance,
)
from app.storage import connect, initialize, upsert_matches


class FakeSnapshot:
    def __init__(self, document_id, data):
        self.id = document_id
        self._data = data

    def to_dict(self):
        return dict(self._data)


class FakeCollection:
    def __init__(self, records):
        self.records = records

    def where(self, field, operator, value):
        return self

    def stream(self):
        return [
            FakeSnapshot(record.get("forecast_id") or record.get("observation_id") or str(index), record)
            for index, record in enumerate(self.records)
        ]


class FakeFirestore:
    def __init__(self, collections):
        self.collections = collections

    def collection(self, name):
        return FakeCollection(self.collections.get(name, []))


class ForecastArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.connection = connect(Path(self.tmp.name) / "archive.sqlite3")
        initialize(self.connection)
        initialize_archive(self.connection)

    def tearDown(self):
        self.connection.close()
        self.tmp.cleanup()

    def record(self):
        forecast = {
            "poisson": {
                "most_likely_score": "2-1",
                "home_win": 0.6, "draw": 0.25, "away_win": 0.15,
            }
        }
        return {
            "forecast_id": forecast_id("fixture-1", "model-1", "2026-12-11"),
            "match_id": "fixture-1",
            "model_version": "model-1",
            "forecast_date": "2026-12-11",
            "kickoff_time": "18:00",
            "competition": "Test League",
            "home_team": "Alpha",
            "away_team": "Beta",
            "generated_at": "2026-12-11T00:00:00+00:00",
            "publication_status": "candidate",
            "forecast": forecast,
        }

    def test_snapshots_are_immutable_and_idempotent(self):
        original = self.record()
        self.assertEqual(save_forecast_snapshots(self.connection, [original]), 1)
        changed = self.record()
        changed["forecast"] = {"poisson": {"most_likely_score": "0-0"}}
        self.assertEqual(save_forecast_snapshots(self.connection, [changed]), 0)
        stored = list_forecast_snapshots(self.connection)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["forecast"]["poisson"]["most_likely_score"], "2-1")

    def test_snapshot_rejects_non_finite_values_before_backend_write(self):
        record = self.record()
        record["forecast"]["poisson"]["home_win"] = float("nan")

        with self.assertRaises(ValueError):
            save_forecast_snapshots(self.connection, [record])

        self.assertEqual(list_forecast_snapshots(self.connection), [])

    def test_snapshot_rejects_non_deterministic_forecast_identity(self):
        record = self.record()
        record["forecast_id"] = "not-the-deterministic-id"

        with self.assertRaises(ValueError):
            save_forecast_snapshots(self.connection, [record])

        self.assertEqual(list_forecast_snapshots(self.connection), [])

    def test_scores_all_candidate_families_and_actual_score_probability(self):
        record = self.record()
        probabilities = [
            {"home_goals": 2, "away_goals": 1, "probability": 0.5},
            {"home_goals": 1, "away_goals": 0, "probability": 0.5},
        ]
        record["forecast"]["poisson"]["score_probabilities"] = probabilities
        record["forecast"]["dixon_coles"] = {
            "home_win": 0.5, "draw": 0.3, "away_win": 0.2,
            "most_likely_score": "2-1", "score_probabilities": probabilities,
        }
        record["forecast"]["elo"] = {
            "home_win": 0.55, "draw": 0.25, "away_win": 0.2,
        }
        record["forecast"]["ml_logistic"] = {
            "home_win": 0.52, "draw": 0.28, "away_win": 0.2,
        }
        save_forecast_snapshots(self.connection, [record])
        match = {
            "match_id": "fixture-1", "competition": "Test League", "season": "2026",
            "match_date": "2026-12-12", "kickoff_time": "18:00",
            "home_team": "Alpha", "away_team": "Beta",
            "home_goals": 2, "away_goals": 1,
            "source": "test", "source_url": "https://example.test",
        }
        upsert_matches(self.connection, [match])
        report = settled_forecast_performance(self.connection)
        self.assertEqual(report["matched_fixture_count_all_families"], 1)
        self.assertEqual(report["matched_sample"]["evaluated_forecast_count"], 1)
        self.assertIsNone(report["matched_sample"]["models"]["elo"]["exact_score_hits"])
        self.assertTrue(report["competition_breakdown"]["Test League"]["withheld"])
        self.assertEqual(report["competition_breakdown"]["Test League"]["matched_sample_count"], 1)
        self.assertAlmostEqual(
            report["models"]["poisson"]["actual_score_log_loss"], -__import__("math").log(0.5)
        )
        self.assertEqual(report["models"]["dixon_coles"]["exact_score_hits"], 1)
        self.assertEqual(report["models"]["elo"]["evaluated_matches"], 1)
        self.assertEqual(report["models"]["ml_logistic"]["evaluated_matches"], 1)

    def test_conflicting_source_results_are_excluded_from_performance(self):
        record = self.record()
        save_forecast_snapshots(self.connection, [record])
        base = {
            "match_id": "fixture-1",
            "competition": "Test League",
            "season": "2026",
            "match_date": "2026-12-12",
            "kickoff_time": "18:00",
            "home_team": "Alpha",
            "away_team": "Beta",
            "home_goals": 2,
            "away_goals": 1,
            "source": "openfootball",
        }
        upsert_matches(self.connection, [{
            **base,
            "source_url": "https://source-a.test/league",
        }])
        upsert_matches(self.connection, [{
            **base,
            "home_goals": 1,
            "source_url": "https://source-b.test/league",
        }])

        report = settled_forecast_performance(self.connection)

        self.assertEqual(report["settled_forecast_count"], 0)
        self.assertEqual(report["unsettled_or_untrusted_forecast_count"], 1)
        self.assertEqual(report["models"]["poisson"]["evaluated_matches"], 0)

    def test_firestore_performance_joins_immutable_forecasts_to_trusted_results(self):
        record = self.record()
        observation = {
            "observation_id": "observation-1",
            "match_id": "fixture-1",
            "competition": "Test League",
            "season": "2026",
            "match_date": "2026-12-12",
            "kickoff_time": "18:00",
            "home_team": "Alpha",
            "away_team": "Beta",
            "home_goals": 2,
            "away_goals": 1,
            "source": "openfootball",
            "source_url": "https://source.test/league",
            "source_checksum": "checksum",
            "observed_at": "2026-12-12T10:00:00+00:00",
        }
        connection = FakeFirestore({
            "forecast_archive": [record],
            "match_observations": [observation],
            "matches": [],
        })

        report = settled_forecast_performance(connection)

        self.assertTrue(report["evaluated"])
        self.assertEqual(report["archived_forecast_count"], 1)
        self.assertEqual(report["settled_forecast_count"], 1)
        self.assertEqual(report["models"]["poisson"]["evaluated_matches"], 1)

    def test_results_are_joined_without_mutating_forecast(self):
        record = self.record()
        save_forecast_snapshots(self.connection, [record])
        match = {
            "match_id": "fixture-1", "competition": "Test League", "season": "2026",
            "match_date": "2026-12-12", "kickoff_time": "18:00",
            "home_team": "Alpha", "away_team": "Beta",
            "home_goals": 2, "away_goals": 1,
            "source": "test", "source_url": "https://example.test",
        }
        upsert_matches(self.connection, [match])
        report = settled_forecast_performance(self.connection)
        self.assertEqual(report["settled_forecast_count"], 1)
        self.assertEqual(report["models"]["poisson"]["exact_score_hits"], 1)
        self.assertAlmostEqual(report["models"]["poisson"]["brier_score"], 0.245)
        self.assertIsNone(report["models"]["poisson"]["actual_score_log_loss"])
        self.assertEqual(report["matched_fixture_count_all_families"], 0)
        stored = list_forecast_snapshots(self.connection)
        self.assertEqual(stored[0]["forecast"]["poisson"]["most_likely_score"], "2-1")


if __name__ == "__main__":
    unittest.main()
