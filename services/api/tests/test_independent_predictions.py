import unittest
from datetime import datetime, timedelta, timezone

from app.forecasting import TOP_SELECTION_CALIBRATION_PROBABILITY_FLOOR
from app.independent_predictions import (
    HIGH_CONFIDENCE_MIN_INDIVIDUAL_PROBABILITY,
    build_high_confidence_calibration,
    evaluate_high_confidence_candidate,
    evaluate_three_source_agreement,
    extract_holdout_high_confidence_calibration,
)


class ThreeSourceAgreementTests(unittest.TestCase):
    def setUp(self):
        self.fixture = {"competition": "Premier League", "match_date": "2027-01-10", "kickoff_time": "17:30", "home_team": "Arsenal", "away_team": "Chelsea"}
        self.now = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
        self.providers = ("provider-a", "provider-b", "provider-c")

    def observations(self, scores=("3-1", "3-1", "3-1")):
        return [{**self.fixture, "kickoff_time": "2027-01-10T17:30:00Z", "provider_id": p, "predicted_score": s,
                 "observed_at": (self.now - timedelta(minutes=10)).isoformat(), "provider_updated_at": "2026-12-25"} for p, s in zip(self.providers, scores)]

    def evaluate(self, rows=None, approved=None):
        return evaluate_three_source_agreement(self.fixture, rows if rows is not None else self.observations(),
            approved_provider_ids=approved or self.providers, now=self.now)

    def test_unanimous_score_is_eligible(self):
        result = self.evaluate()
        self.assertTrue(result.publishable)
        self.assertEqual(result.agreed_score, "3-1")

    def test_dissenting_score_is_rejected(self):
        self.assertFalse(self.evaluate(self.observations(("3-1", "3-1", "2-1"))).publishable)

    def test_missing_or_duplicate_provider_is_rejected(self):
        self.assertFalse(self.evaluate(self.observations()[:2]).publishable)
        rows = self.observations()
        rows[2]["provider_id"] = "provider-a"
        self.assertFalse(self.evaluate(rows).publishable)

    def test_non_three_provider_configuration_is_rejected(self):
        self.assertFalse(self.evaluate(approved=("provider-a", "provider-b")).publishable)

    def test_fixture_mismatch_and_invalid_score_are_rejected(self):
        rows = self.observations()
        rows[1]["away_team"] = "Manchester City"
        self.assertFalse(self.evaluate(rows).publishable)
        rows = self.observations()
        rows[0]["predicted_score"] = "3:1"
        self.assertFalse(self.evaluate(rows).publishable)

    def test_stale_and_future_observations_are_rejected(self):
        rows = self.observations()
        rows[0]["observed_at"] = (self.now - timedelta(hours=25)).isoformat()
        self.assertFalse(self.evaluate(rows).publishable)
        rows = self.observations()
        rows[0]["observed_at"] = (self.now + timedelta(minutes=1)).isoformat()
        self.assertFalse(self.evaluate(rows).publishable)

    def test_local_fixture_clock_uses_provider_utc_kickoff_and_blocks_after_kickoff(self):
        self.assertTrue(self.evaluate().publishable)
        rows = self.observations()
        rows[0].pop("kickoff_time")
        self.assertFalse(self.evaluate(rows).publishable)
        after_kickoff = datetime(2027, 1, 10, 18, 0, tzinfo=timezone.utc)
        result = evaluate_three_source_agreement(self.fixture, self.observations(), approved_provider_ids=self.providers, now=after_kickoff)
        self.assertFalse(result.publishable)

    def test_rejects_stale_provider_origin_update(self):
        rows = self.observations()
        rows[1]["provider_updated_at"] = "2026-12-23"
        self.assertFalse(self.evaluate(rows).publishable)

    def test_providers_must_agree_on_kickoff_time(self):
        rows = self.observations()
        rows[2]["kickoff_time"] = "2027-01-10T18:00:00Z"
        self.assertFalse(self.evaluate(rows).publishable)

    def test_normalizes_case_and_whitespace_only(self):
        rows = self.observations()
        rows[0]["competition"] = " premier   league "
        rows[0]["home_team"] = "ARSENAL"
        self.assertTrue(self.evaluate(rows).publishable)
        rows[0]["home_team"] = "Arsenal FC"
        self.assertFalse(self.evaluate(rows).publishable)


class HighConfidenceTests(unittest.TestCase):
    def setUp(self):
        self.models = {
            "poisson": {"home": .78, "draw": .14, "away": .08},
            "dixon_coles": {"home": .75, "draw": .16, "away": .09},
            "elo": {"home": .73, "draw": .17, "away": .10},
            "ml_logistic": {"home": .71, "draw": .18, "away": .11},
        }
        self.calibration = {"home": {
            model: {"sample_count": 500, "distinct_match_dates": 60, "expected_calibration_error": .03,
                    "brier_score": .56, "baseline_brier_score": .60,
                    "accuracy_lower_bound": .68, "probability_threshold": .65}
            for model in self.models
        }}

    def test_holdout_calibration_threshold_matches_live_selection_floor(self):
        self.assertEqual(TOP_SELECTION_CALIBRATION_PROBABILITY_FLOOR, HIGH_CONFIDENCE_MIN_INDIVIDUAL_PROBABILITY)

    def test_consensus_with_per_model_calibration_passes(self):
        result = evaluate_high_confidence_candidate(self.models, self.calibration)
        self.assertTrue(result.publishable)
        self.assertEqual(result.selection, "home")
        self.assertEqual(len(result.agreeing_models), 4)

    def test_insufficient_sample_or_poor_calibration_fails(self):
        self.calibration["home"]["poisson"]["sample_count"] = 299
        self.assertFalse(evaluate_high_confidence_candidate(self.models, self.calibration).publishable)
        self.calibration["home"]["poisson"]["sample_count"] = 500
        self.calibration["home"]["poisson"]["expected_calibration_error"] = .09
        self.assertFalse(evaluate_high_confidence_candidate(self.models, self.calibration).publishable)

    def test_brier_must_beat_matched_baseline(self):
        self.calibration["home"]["poisson"]["brier_score"] = .60
        self.assertFalse(evaluate_high_confidence_candidate(self.models, self.calibration).publishable)

    def test_each_agreeing_model_must_meet_probability_floor(self):
        self.models["ml_logistic"] = {"home": .64, "draw": .25, "away": .11}
        self.assertFalse(evaluate_high_confidence_candidate(self.models, self.calibration).publishable)

    def test_disagreement_invalid_probabilities_and_missing_evidence_fail(self):
        self.models["elo"] = {"home": .1, "draw": .2, "away": .7}
        self.models["ml_logistic"] = {"home": .1, "draw": .2, "away": .7}
        self.assertFalse(evaluate_high_confidence_candidate(self.models, self.calibration).publishable)
        self.models["ml_logistic"] = {"home": 1.2, "draw": 0, "away": 0}
        self.assertFalse(evaluate_high_confidence_candidate(self.models, self.calibration).publishable)
        self.assertFalse(evaluate_high_confidence_candidate(self.models, {}).publishable)

    def test_extracts_only_chronological_holdout_top_selection_evidence(self):
        holdout = {
            "chronological": True, "same_day_results_excluded": True, "holdout_matches": 900, "holdout_unique_dates": 60,
            "models": {"poisson": {"top_selection_calibration": {"home": {
                "sample_count": 420, "expected_calibration_error": .03,
                "brier_score": .15, "baseline_brier_score": .17,
                "accuracy_lower_bound": .66, "probability_threshold": .65,
            }}}},
        }
        extracted = extract_holdout_high_confidence_calibration(holdout)
        self.assertEqual(extracted["home"]["poisson"]["sample_count"], 420)
        holdout["same_day_results_excluded"] = False
        self.assertEqual(extract_holdout_high_confidence_calibration(holdout), {})
        holdout["same_day_results_excluded"] = True
        holdout["holdout_unique_dates"] = 29
        self.assertEqual(extract_holdout_high_confidence_calibration(holdout), {})

    def test_calibration_builder_counts_only_latest_snapshot_per_fixture(self):
        probabilities_home = {"home_win": .9, "draw": .05, "away_win": .05}
        probabilities_away = {"home_win": .1, "draw": .1, "away_win": .8}
        records = [
            {
                "match_id": "repeated-fixture",
                "generated_at": "2026-12-20T10:00:00+00:00",
                "forecast": {"poisson": probabilities_home},
            },
            {
                "match_id": "repeated-fixture",
                "generated_at": "2026-12-24T10:00:00+00:00",
                "forecast": {"poisson": probabilities_away},
            },
        ]
        report = build_high_confidence_calibration(
            records,
            {"repeated-fixture": {"match_date": "2026-12-24", "home_goals": 2, "away_goals": 0}},
            model_families=("poisson",),
        )
        self.assertEqual(report["away"]["poisson"]["sample_count"], 1)
        self.assertEqual(report["home"], {})

    def test_calibration_builder_uses_only_settled_top_selection_samples(self):
        records = []
        actual = {}
        model_names = tuple(self.models)
        for index in range(300):
            confidence = .9 if index < 150 else .7
            hit = index < 135 or 150 <= index < 255
            match_id = f"fixture-{index}"
            probabilities = {"home_win": confidence, "draw": (1-confidence)/2, "away_win": (1-confidence)/2}
            records.append({"match_id": match_id, "forecast": {name: probabilities for name in model_names}})
            match_date = (datetime(2025, 1, 1) + timedelta(days=index % 60)).date().isoformat()
            actual[match_id] = {"match_date": match_date, "home_goals": 2, "away_goals": 0} if hit else {"match_date": match_date, "home_goals": 0, "away_goals": 1}

        report = build_high_confidence_calibration(records, actual)
        evidence = report["home"]["poisson"]
        self.assertEqual(evidence["sample_count"], 300)
        self.assertEqual(evidence["distinct_match_dates"], 60)
        self.assertLessEqual(evidence["expected_calibration_error"], 0.001)
        self.assertGreater(evidence["baseline_brier_score"], evidence["brier_score"])
        self.assertGreaterEqual(evidence["accuracy_lower_bound"], .65)
        decision = evaluate_high_confidence_candidate(self.models, report)
        self.assertTrue(decision.publishable)
        report["home"]["poisson"]["distinct_match_dates"] = 29
        self.assertFalse(evaluate_high_confidence_candidate(self.models, report).publishable)


if __name__ == "__main__":
    unittest.main()
