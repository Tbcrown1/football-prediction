import unittest

from app.model_governance import evaluate_promotion_eligibility


class ModelGovernanceTests(unittest.TestCase):
    def test_insufficient_history_never_promotes(self):
        report = {
            "chronological": True,
            "same_day_results_excluded": True,
            "baseline_brier_score": 0.60,
            "models": {
                "poisson": {
                    "evaluated_matches": 20,
                    "brier_score": 0.40,
                    "log_loss": 0.9,
                }
            },
        }
        result = evaluate_promotion_eligibility(report, minimum_matches=300)
        self.assertFalse(result["eligible"])
        self.assertIsNone(result["promoted_model"])

    def test_missing_chronology_never_promotes(self):
        result = evaluate_promotion_eligibility({
            "chronological": False,
            "same_day_results_excluded": True,
            "baseline_brier_score": 0.6,
            "models": {},
        })
        self.assertFalse(result["eligible"])

    def test_candidate_uses_its_own_matched_baseline(self):
        report = {
            "chronological": True,
            "same_day_results_excluded": True,
            "baseline_brier_score": 0.90,
            "models": {
                "model": {
                    "evaluated_matches": 500,
                    "brier_score": 0.55,
                    "baseline_brier_score": 0.555,
                    "log_loss": 0.9,
                }
            },
        }
        result = evaluate_promotion_eligibility(report, minimum_matches=300)
        self.assertFalse(result["eligible"])
        self.assertFalse(result["candidates"]["model"]["eligible"])

    def test_promotes_only_model_passing_all_gates(self):
        report = {
            "chronological": True,
            "same_day_results_excluded": True,
            "baseline_brier_score": 0.60,
            "models": {
                "weak": {"evaluated_matches": 500, "brier_score": 0.61, "log_loss": 1.1},
                "strong": {"evaluated_matches": 500, "brier_score": 0.55, "log_loss": 0.95},
            },
        }
        result = evaluate_promotion_eligibility(report, minimum_matches=300)
        self.assertTrue(result["eligible"])
        self.assertEqual(result["promoted_model"], "strong")
        self.assertFalse(result["candidates"]["weak"]["eligible"])


if __name__ == "__main__":
    unittest.main()
