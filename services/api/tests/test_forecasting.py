import unittest
from datetime import date, timedelta

from app.forecasting import (
    completed_before, estimate_goal_rates, forecast_fixture, chronological_backtest, chronological_holdout_backtest,
)
from app.models.elo import outcome_probabilities, ratings_before
from app.models.ml_outcome import fit_model, predict_probabilities


def make_match(match_id, day, home, away, hg, ag, competition="Test League"):
    return {
        "match_id": match_id, "competition": competition, "match_date": day,
        "home_team": home, "away_team": away,
        "home_goals": hg, "away_goals": ag,
    }


class ForecastingTests(unittest.TestCase):
    def setUp(self):
        self.history = []
        for index in range(6):
            day = f"2025-08-{index + 1:02d}"
            self.history.append(make_match(f"h{index}", day, "Home FC", f"Opponent {index}", 2, 0))
            self.history.append(make_match(f"a{index}", day, f"Opponent A{index}", "Away FC", 0, 1))

    def test_history_excludes_same_day_and_future(self):
        target = make_match("target", "2025-08-07", "Home FC", "Away FC", None, None)
        prior = completed_before(self.history, "Test League", "2025-08-07")
        self.assertEqual(len(prior), 12)
        self.assertIsNone(estimate_goal_rates(target, self.history, min_team_matches=7))

    def test_forecast_contains_separate_model_outputs(self):
        target = make_match("target", "2025-08-08", "Home FC", "Away FC", None, None)
        forecast = forecast_fixture(target, self.history, min_team_matches=5)
        self.assertIsNotNone(forecast)
        self.assertGreater(forecast["expected_home_goals"], 0)
        for name in ("poisson", "dixon_coles"):
            model = forecast[name]
            self.assertAlmostEqual(
                model["home_win"] + model["draw"] + model["away_win"], 1.0, places=6
            )
            self.assertIn("-", model["most_likely_score"])
            self.assertAlmostEqual(
                sum(row["probability"] for row in model["score_probabilities"]), 1.0, places=6
            )
        self.assertIsNotNone(forecast["elo"])
        self.assertAlmostEqual(
            forecast["elo"]["home_win"] + forecast["elo"]["draw"] + forecast["elo"]["away_win"],
            1.0, places=6
        )

    def test_elo_ignores_same_day_and_future_results(self):
        target = make_match("target", "2025-08-08", "Home FC", "Away FC", None, None)
        future = make_match("future", "2025-08-09", "Home FC", "Away FC", 0, 9)
        ratings_a, _ = ratings_before(self.history, "Test League", "2025-08-08")
        ratings_b, _ = ratings_before(self.history + [future], "Test League", "2025-08-08")
        self.assertEqual(ratings_a, ratings_b)
        probabilities = outcome_probabilities(target, self.history)
        self.assertIsNotNone(probabilities)
        self.assertAlmostEqual(
            probabilities["home_win"] + probabilities["draw"] + probabilities["away_win"],
            1.0, places=6
        )

    def test_backtest_reports_independent_models(self):
        teams = ["A FC", "B FC", "C FC", "D FC"]
        fixtures = []
        day = 1
        for _ in range(12):
            for home, away in (
                (teams[0], teams[1]), (teams[1], teams[2]),
                (teams[2], teams[3]), (teams[3], teams[0]),
                (teams[1], teams[0]), (teams[2], teams[1]),
                (teams[3], teams[2]), (teams[0], teams[3]),
            ):
                fixtures.append(make_match(
                    f"bt-{day}", (date(2025, 9, 1) + timedelta(days=day - 1)).isoformat(), home, away,
                    day % 3, (day // 2) % 3
                ))
                day += 1
        report = chronological_backtest(fixtures, min_team_matches=2)
        self.assertTrue(report["chronological"])
        self.assertTrue(report["same_day_results_excluded"])
        self.assertEqual(
            set(report["models"]), {"poisson", "dixon_coles", "elo", "ml_logistic"}
        )
        self.assertEqual(report["model_version"], "candidate-comparison-0.3")
        self.assertIsNotNone(report["baseline_brier_score"])
        self.assertGreater(report["models"]["poisson"]["evaluated_matches"], 0)
        self.assertGreater(report["models"]["elo"]["evaluated_matches"], 0)
        self.assertGreater(report["models"]["ml_logistic"]["evaluated_matches"], 0)

    def test_logistic_model_trains_only_from_prior_match_features(self):
        teams = ["A FC", "B FC", "C FC", "D FC"]
        fixtures = []
        day = 1
        for _ in range(12):
            for home, away in (
                (teams[0], teams[1]), (teams[1], teams[2]),
                (teams[2], teams[3]), (teams[3], teams[0]),
                (teams[1], teams[0]), (teams[2], teams[1]),
                (teams[3], teams[2]), (teams[0], teams[3]),
            ):
                fixtures.append(make_match(
                    f"ml-{day}", (date(2025, 9, 1) + timedelta(days=day - 1)).isoformat(),
                    home, away, day % 3, (day // 2) % 3
                ))
                day += 1
        model = fit_model(fixtures, "Test League")
        self.assertIsNotNone(model)
        self.assertGreaterEqual(model["training_examples"], 40)
        target = make_match("future", "2026-01-01", "A FC", "C FC", None, None)
        probabilities = predict_probabilities(target, fixtures, model)
        self.assertIsNotNone(probabilities)
        self.assertAlmostEqual(
            probabilities["home_win"] + probabilities["draw"] + probabilities["away_win"],
            1.0, places=6
        )

    def test_holdout_is_later_date_segment_and_reports_calibration(self):
        from app.forecasting import chronological_holdout_backtest
        teams = ["A FC", "B FC", "C FC", "D FC"]
        fixtures = []
        day = 1
        for _ in range(12):
            for home, away in (
                (teams[0], teams[1]), (teams[1], teams[2]),
                (teams[2], teams[3]), (teams[3], teams[0]),
                (teams[1], teams[0]), (teams[2], teams[1]),
                (teams[3], teams[2]), (teams[0], teams[3]),
            ):
                fixtures.append(make_match(
                    f"ho-{day}", (date(2025, 9, 1) + timedelta(days=day - 1)).isoformat(),
                    home, away, day % 3, (day // 2) % 3
                ))
                day += 1
        report = chronological_holdout_backtest(
            fixtures, min_team_matches=2, train_fraction=0.7, calibration_bins=5
        )
        self.assertTrue(report["chronological"])
        self.assertTrue(report["same_day_results_excluded"])
        self.assertGreater(report["holdout_matches"], 0)
        self.assertGreater(report["holdout_start_date"], "2025-09-01")
        self.assertGreaterEqual(report["holdout_end_date"], report["holdout_start_date"])
        self.assertEqual(
            report["evaluation_method"],
            "walk_forward_chronological_holdout",
        )
        self.assertIn("calibration", report["models"]["poisson"])
        self.assertIn("ml_logistic", report["models"])
        self.assertGreater(report["models"]["ml_logistic"]["evaluated_matches"], 0)
        self.assertIn("expected_calibration_error",
                      report["models"]["poisson"]["calibration"]["draw"])


if __name__ == "__main__":
    unittest.main()
