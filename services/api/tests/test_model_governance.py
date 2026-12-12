import unittest

from app.model_governance import evaluate_promotion_eligibility


def reports(*, rolling_count=500, holdout_count=350, rolling_brier=0.55,
            rolling_baseline=0.60, holdout_brier=0.54, holdout_baseline=0.60):
    rolling = {
        "chronological": True,
        "same_day_results_excluded": True,
        "baseline_brier_score": rolling_baseline,
        "evaluation_window": {
            "rolling_start_date": "2024-08-01",
            "rolling_end_date": "2025-07-31",
            "rolling_unique_dates": 120,
            "holdout_start_date": "2025-08-01",
        },
        "models": {
            "candidate": {
                "evaluated_matches": rolling_count,
                "evaluated_unique_dates": 90,
                "brier_score": rolling_brier,
                "baseline_brier_score": rolling_baseline,
                "log_loss": 0.95,
                "baseline_log_loss": 1.0,
            }
        },
    }
    holdout = {
        "chronological": True,
        "same_day_results_excluded": True,
        "holdout_matches": holdout_count,
        "holdout_start_date": "2025-08-01",
        "holdout_end_date": "2026-05-31",
        "holdout_unique_dates": 60,
        "models": {
            "candidate": {
                "evaluated_matches": holdout_count,
                "evaluated_unique_dates": 45,
                "brier_score": holdout_brier,
                "baseline_brier_score": holdout_baseline,
                "log_loss": 0.94,
                "baseline_log_loss": 1.0,
            }
        },
    }
    return rolling, holdout


class ModelGovernanceTests(unittest.TestCase):
    def test_missing_holdout_never_promotes(self):
        rolling, _ = reports()
        result = evaluate_promotion_eligibility(rolling)
        self.assertFalse(result["eligible"])
        self.assertIsNone(result["promoted_model"])

    def test_insufficient_rolling_history_never_promotes(self):
        rolling, holdout = reports(rolling_count=20)
        result = evaluate_promotion_eligibility(rolling, holdout_report=holdout)
        self.assertFalse(result["eligible"])

    def test_insufficient_unique_dates_never_promotes(self):
        rolling, holdout = reports()
        rolling["evaluation_window"]["rolling_unique_dates"] = 12

        result = evaluate_promotion_eligibility(
            rolling,
            holdout_report=holdout,
        )

        self.assertFalse(result["eligible"])
        self.assertIn("distinct target dates", result["reason"])

    def test_candidate_needs_broad_dates_in_its_own_predictions(self):
        rolling, holdout = reports()
        holdout["models"]["candidate"]["evaluated_unique_dates"] = 12

        result = evaluate_promotion_eligibility(
            rolling,
            holdout_report=holdout,
        )

        self.assertFalse(result["eligible"])
        self.assertFalse(result["candidates"]["candidate"]["eligible"])
        self.assertEqual(
            result["candidates"]["candidate"]["holdout_unique_dates"],
            12,
        )

    def test_candidate_log_loss_must_not_exceed_matched_baseline(self):
        rolling, holdout = reports()
        holdout["models"]["candidate"]["log_loss"] = 1.01

        result = evaluate_promotion_eligibility(
            rolling,
            holdout_report=holdout,
        )

        self.assertFalse(result["eligible"])
        self.assertFalse(result["candidates"]["candidate"]["eligible"])

    def test_insufficient_holdout_history_never_promotes(self):
        rolling, holdout = reports(holdout_count=25)
        result = evaluate_promotion_eligibility(rolling, holdout_report=holdout)
        self.assertFalse(result["eligible"])

    def test_holdout_must_be_chronological(self):
        rolling, holdout = reports()
        holdout["chronological"] = False
        result = evaluate_promotion_eligibility(rolling, holdout_report=holdout)
        self.assertFalse(result["eligible"])

    def test_mismatched_holdout_boundaries_never_promote(self):
        rolling, holdout = reports()
        rolling["evaluation_window"]["holdout_start_date"] = "2025-08-02"

        result = evaluate_promotion_eligibility(
            rolling,
            holdout_report=holdout,
        )

        self.assertFalse(result["eligible"])
        self.assertIn("same holdout boundary", result["reason"])

    def test_overlapping_rolling_and_holdout_windows_never_promote(self):
        rolling, holdout = reports()
        rolling["evaluation_window"]["rolling_end_date"] = "2025-08-01"

        result = evaluate_promotion_eligibility(
            rolling,
            holdout_report=holdout,
        )

        self.assertFalse(result["eligible"])
        self.assertIsNone(result["promoted_model"])
        self.assertIn("disjoint", result["reason"])

    def test_candidate_must_beat_both_baselines(self):
        rolling, holdout = reports(holdout_brier=0.60, holdout_baseline=0.60)
        result = evaluate_promotion_eligibility(rolling, holdout_report=holdout)
        self.assertFalse(result["eligible"])
        self.assertFalse(result["candidates"]["candidate"]["eligible"])

    def test_promotes_only_candidate_passing_both_gates(self):
        rolling, holdout = reports()
        result = evaluate_promotion_eligibility(rolling, holdout_report=holdout)
        self.assertTrue(result["eligible"])
        self.assertEqual(result["promoted_model"], "candidate")


if __name__ == "__main__":
    unittest.main()
