
import unittest
from unittest.mock import patch, MagicMock

from app.jobs import evaluate_models


class EvaluateModelsTests(unittest.TestCase):
    def test_evaluation_uses_only_trusted_completed_history(self):
        connection = MagicMock()

        valid_match = {
            "match_id": "valid-1",
            "competition": "Test League",
            "season": "2026-27",
            "match_date": "2026-08-01",
            "home_team": "Alpha FC",
            "away_team": "Beta FC",
            "home_goals": 2,
            "away_goals": 1,
        }

        holdout_match = {
            "match_id": "holdout-1",
            "competition": "Test League",
            "season": "2026-27",
            "match_date": "2026-08-02",
            "home_team": "Epsilon FC",
            "away_team": "Zeta FC",
            "home_goals": 1,
            "away_goals": 0,
        }

        invalid_match = {
            "match_id": "invalid-1",
            "competition": "Test League",
            "season": "2026-27",
            "match_date": "2026-08-02",
            "home_team": "Gamma FC",
            "away_team": "Delta FC",
            "home_goals": True,
            "away_goals": 0,
        }

        raw_matches = [valid_match, holdout_match, invalid_match]
        backtest_report = {"models": {}, "chronological": True}
        holdout_report = {
            "models": {},
            "chronological": True,
            "holdout_start_date": "2026-08-02",
            "holdout_end_date": "2026-08-02",
        }
        governance_report = {"eligible": False, "promoted_model": None}

        with (
            patch.object(evaluate_models, "connect", return_value=connection),
            patch.object(evaluate_models, "initialize"),
            patch.object(evaluate_models, "load_matches", return_value=raw_matches),
            patch.object(
                evaluate_models,
                "chronological_backtest",
                return_value=backtest_report,
            ) as backtest,
            patch.object(
                evaluate_models,
                "chronological_holdout_backtest",
                return_value=holdout_report,
            ) as holdout,
            patch.object(
                evaluate_models,
                "evaluate_promotion_eligibility",
                return_value=governance_report,
            ),
            patch.object(evaluate_models, "save_model_evaluation") as save_evaluation,
        ):
            result = evaluate_models.run()

        backtest.assert_called_once_with([valid_match])
        holdout.assert_called_once_with([valid_match, holdout_match])

        self.assertEqual(result["stored_matches"], 3)
        self.assertEqual(result["raw_completed_matches"], 3)
        self.assertEqual(result["trusted_completed_matches"], 2)
        self.assertEqual(result["excluded_completed_matches"], 1)
        self.assertEqual(
            result["evaluation"]["evaluation_window"]["rolling_end_date"],
            "2026-08-01",
        )
        self.assertEqual(
            result["evaluation"]["evaluation_window"]["rolling_unique_dates"],
            1,
        )

        save_evaluation.assert_called_once()
        self.assertEqual(save_evaluation.call_args.args[1], 2)
        connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
