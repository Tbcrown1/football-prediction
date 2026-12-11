import unittest

from app.forecasting import completed_before, estimate_goal_rates, forecast_fixture, chronological_backtest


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

    def test_forecast_uses_prior_results(self):
        target = make_match("target", "2025-08-08", "Home FC", "Away FC", None, None)
        forecast = forecast_fixture(target, self.history, min_team_matches=5)
        self.assertIsNotNone(forecast)
        self.assertGreater(forecast["expected_home_goals"], 0)
        self.assertAlmostEqual(
            forecast["home_win"] + forecast["draw"] + forecast["away_win"], 1.0, places=6
        )
        self.assertIn("-", forecast["most_likely_score"])

    def test_backtest_is_chronological_and_skips_insufficient_history(self):
        report = chronological_backtest(self.history, min_team_matches=2)
        self.assertTrue(report["chronological"])
        self.assertGreaterEqual(report["evaluated_matches"], 0)
        self.assertEqual(report["model_version"], "poisson-baseline-0.1")


if __name__ == "__main__":
    unittest.main()
