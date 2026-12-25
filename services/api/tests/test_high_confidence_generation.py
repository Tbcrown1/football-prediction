import unittest
from datetime import datetime, timedelta, timezone

from app.jobs.generate_high_confidence import generate_candidates


class HighConfidenceGenerationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
        self.models = {
            "poisson": {"home_win": .78, "draw": .14, "away_win": .08},
            "dixon_coles": {"home_win": .75, "draw": .16, "away_win": .09},
            "elo": {"home_win": .73, "draw": .17, "away_win": .10},
            "ml_logistic": {"home_win": .71, "draw": .18, "away_win": .11},
        }
        self.calibration_archive = []
        self.actual_results = {}
        for index in range(300):
            confidence = .9 if index < 150 else .7
            hit = index < 135 or 150 <= index < 255
            match_id = f"calibration-{index}"
            model = {"home_win": confidence, "draw": (1-confidence)/2, "away_win": (1-confidence)/2}
            self.calibration_archive.append({"match_id": match_id, "forecast": {name: model for name in self.models}})
            match_date = (datetime(2026, 1, 1) + timedelta(days=index % 60)).date().isoformat()
            self.actual_results[match_id] = (
                {"match_date": match_date, "home_goals": 2, "away_goals": 0}
                if hit else {"match_date": match_date, "home_goals": 0, "away_goals": 1}
            )
        self.fixtures = [{
            "match_id": "upcoming-1", "match_date": "2027-01-10", "competition": "Premier League",
            "home_team": "Arsenal", "away_team": "Chelsea", "kickoff_time": "17:30",
        }]

    def test_creates_candidate_only_after_all_model_and_calibration_gates(self):
        result = generate_candidates(
            self.fixtures, [], self.calibration_archive, self.actual_results,
            now=self.now,
            model_fitter=lambda history, competition: {"model": "fit"},
            forecast_function=lambda fixture, history, **kwargs: {
                "model_version": "model-v1", **self.models,
            },
        )
        self.assertEqual(result["evaluated_candidates"], 1)
        self.assertEqual(result["publishable_candidates"], 1)
        snapshot = result["snapshots"][0]
        self.assertEqual(snapshot["selection"], "home")
        self.assertEqual(snapshot["match_id"], "upcoming-1")
        self.assertEqual(len(snapshot["agreeing_models"]), 4)

    def test_withholds_candidates_without_sufficient_calibration(self):
        result = generate_candidates(
            self.fixtures, [], [], {},
            now=self.now,
            model_fitter=lambda history, competition: None,
            forecast_function=lambda fixture, history, **kwargs: {"model_version": "model-v1", **self.models},
        )
        self.assertEqual(result["publishable_candidates"], 0)
        self.assertTrue(result["withheld_reasons"])


if __name__ == "__main__":
    unittest.main()
