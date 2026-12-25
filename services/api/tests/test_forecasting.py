import unittest
from datetime import date, timedelta
from unittest.mock import patch

from app.forecasting import (
    completed_before, estimate_goal_rates, forecast_fixture, chronological_backtest, chronological_holdout_backtest,
)
from app.models.elo import expected_score, outcome_probabilities, ratings_before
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

    def test_elo_same_day_fixtures_share_the_same_opening_ratings(self):
        same_day = [
            make_match("ab", "2025-08-01", "A FC", "B FC", 2, 0),
            make_match("ac", "2025-08-01", "A FC", "C FC", 0, 1),
        ]

        ratings, score_pairs = ratings_before(
            same_day,
            "Test League",
            "2025-08-02",
        )

        home_expected = expected_score(1500.0, 1500.0, 60.0)
        away_expected = expected_score(1500.0, 1500.0, -60.0)
        expected_a = 1500.0 + 20.0 * (1.0 - home_expected) + 20.0 * (0.0 - home_expected)
        expected_b = 1500.0 + 20.0 * (0.0 - away_expected)
        expected_c = 1500.0 + 20.0 * (1.0 - away_expected)

        self.assertAlmostEqual(ratings["A FC"], expected_a)
        self.assertAlmostEqual(ratings["B FC"], expected_b)
        self.assertAlmostEqual(ratings["C FC"], expected_c)
        self.assertEqual(score_pairs, [(2, 0), (0, 1)])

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

    def test_holdout_trains_ml_once_per_competition_and_date(self):
        prior = make_match("prior", "2025-08-01", "A FC", "B FC", 1, 0)
        prior_two = make_match("prior-2", "2025-08-02", "C FC", "D FC", 0, 0)
        target_one = make_match("target-1", "2025-08-03", "A FC", "C FC", 1, 0)
        target_two = make_match("target-2", "2025-08-04", "B FC", "D FC", 0, 0)
        model = {
            "home_win": 0.5,
            "draw": 0.3,
            "away_win": 0.2,
            "most_likely_score": "1-0",
            "score_probabilities": [
                {"home_goals": 1, "away_goals": 0, "probability": 0.5},
            ],
        }
        forecast = {
            "poisson": model,
            "dixon_coles": model,
            "elo": model,
            "expected_home_goals": 1.2,
            "expected_away_goals": 0.8,
        }

        with (
            patch("app.forecasting.forecast_fixture", return_value=forecast),
            patch("app.forecasting.fit_ml_model", return_value={"weights": []}) as fit,
            patch("app.forecasting.ml_probabilities", return_value=model),
        ):
            report = chronological_holdout_backtest(
                [prior, prior_two, target_one, target_two],
                train_fraction=0.5,
            )

        self.assertEqual(report["holdout_target_match_count"], 2)
        self.assertEqual(fit.call_count, 1)
        self.assertEqual(fit.call_args.args[0], [prior, prior_two])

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
        from unittest.mock import patch
        high_probability = {"home_win": .80, "draw": .12, "away_win": .08}
        model_forecast = {
            "expected_home_goals": 1.2, "expected_away_goals": 1.0,
            "poisson": {**high_probability, "most_likely_score": "1-0"},
            "dixon_coles": {**high_probability, "most_likely_score": "1-0"},
            "elo": high_probability,
        }
        with patch("app.forecasting.forecast_fixture", return_value=model_forecast), \
             patch("app.forecasting.ml_probabilities", return_value=high_probability):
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
        self.assertIn("top_selection_calibration", report["models"]["poisson"])
        self.assertGreater(sum(item["sample_count"] for item in report["models"]["poisson"]["top_selection_calibration"].values()), 0)
        self.assertIn("ml_logistic", report["models"])
        self.assertGreater(report["models"]["ml_logistic"]["evaluated_matches"], 0)
        self.assertGreater(report["holdout_unique_dates"], 0)
        self.assertIsNotNone(report["models"]["poisson"]["score_log_loss"])
        self.assertIsNotNone(report["models"]["poisson"]["baseline_log_loss"])
        self.assertGreater(report["expected_goals"]["evaluated_matches"], 0)
        self.assertIn("expected_calibration_error",
                      report["models"]["poisson"]["calibration"]["draw"])


if __name__ == "__main__":
    unittest.main()
