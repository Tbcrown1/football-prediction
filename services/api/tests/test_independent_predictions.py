import unittest
from datetime import datetime, timezone

from app.independent_predictions.consensus import SourcePrediction, evaluate_three_source_agreement
from app.independent_predictions.high_confidence import (
    build_high_confidence_candidates,
    evaluate_high_confidence_candidate,
)


NOW = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
PROVIDERS = ("sportmonks", "api_dados", "provider_three")


def prediction(provider, score=(3, 1), **changes):
    values = {
        "provider": provider,
        "competition": "English Premier League",
        "match_date": "2026-12-26",
        "home_team": "Arsenal",
        "away_team": "Chelsea",
        "home_goals": score[0],
        "away_goals": score[1],
        "kickoff_at": "2026-12-26T15:00:00+00:00",
        "captured_at": "2026-12-25T08:30:00+00:00",
    }
    values.update(changes)
    return SourcePrediction(**values)


class ThreeSourceAgreementTests(unittest.TestCase):
    def test_publishes_only_three_identical_fresh_scores_for_same_future_fixture(self):
        result = evaluate_three_source_agreement(
            [prediction(provider) for provider in PROVIDERS], PROVIDERS, now=NOW
        )
        self.assertTrue(result["publish"])
        self.assertEqual(result["agreed_score"], "3-1")

    def test_disagreement_is_rejected(self):
        rows = [prediction(PROVIDERS[0]), prediction(PROVIDERS[1]), prediction(PROVIDERS[2], (2, 1))]
        self.assertEqual(evaluate_three_source_agreement(rows, PROVIDERS, now=NOW)["reason"], "scoreline_disagreement")

    def test_missing_or_duplicate_provider_is_rejected(self):
        rows = [prediction(PROVIDERS[0]), prediction(PROVIDERS[1]), prediction(PROVIDERS[1])]
        self.assertEqual(evaluate_three_source_agreement(rows, PROVIDERS, now=NOW)["reason"], "missing_or_duplicate_provider")

    def test_fixture_mismatch_is_rejected(self):
        rows = [prediction(PROVIDERS[0]), prediction(PROVIDERS[1], away_team="Liverpool"), prediction(PROVIDERS[2])]
        self.assertEqual(evaluate_three_source_agreement(rows, PROVIDERS, now=NOW)["reason"], "fixture_identity_mismatch")

    def test_stale_prediction_is_rejected(self):
        rows = [prediction(PROVIDERS[0], captured_at="2026-12-23T00:00:00+00:00"), prediction(PROVIDERS[1]), prediction(PROVIDERS[2])]
        self.assertEqual(evaluate_three_source_agreement(rows, PROVIDERS, now=NOW)["reason"], "stale_provider_prediction")

    def test_kickoff_passed_is_rejected(self):
        rows = [prediction(provider, kickoff_at="2026-12-24T15:00:00+00:00") for provider in PROVIDERS]
        self.assertEqual(evaluate_three_source_agreement(rows, PROVIDERS, now=NOW)["reason"], "match_not_upcoming")

    def test_naive_timestamps_are_rejected(self):
        rows = [prediction(PROVIDERS[0], captured_at="2026-12-25T08:30:00"), prediction(PROVIDERS[1]), prediction(PROVIDERS[2])]
        self.assertEqual(evaluate_three_source_agreement(rows, PROVIDERS, now=NOW)["reason"], "invalid_fixture_or_timestamp")

    def test_kickoff_time_conflict_is_rejected(self):
        rows = [
            prediction(PROVIDERS[0]),
            prediction(PROVIDERS[1], kickoff_at="2026-12-26T16:00:00+00:00"),
            prediction(PROVIDERS[2]),
        ]
        self.assertEqual(evaluate_three_source_agreement(rows, PROVIDERS, now=NOW)["reason"], "kickoff_time_mismatch")

    def test_empty_provider_configuration_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_three_source_agreement([], ("sportmonks", "", "provider_three"), now=NOW)

    def test_unusable_team_name_is_rejected(self):
        rows = [
            prediction(PROVIDERS[0], home_team="!!!"),
            prediction(PROVIDERS[1], home_team="!!!"),
            prediction(PROVIDERS[2], home_team="!!!"),
        ]
        self.assertEqual(evaluate_three_source_agreement(rows, PROVIDERS, now=NOW)["reason"], "invalid_fixture_or_timestamp")


class HighConfidenceTests(unittest.TestCase):
    def setUp(self):
        self.probabilities = {
            "poisson": {"home_win": 0.80, "draw": 0.12, "away_win": 0.08},
            "elo": {"home_win": 0.76, "draw": 0.15, "away_win": 0.09},
        }
        window = {
            "evaluated_matches": 500,
            "evaluated_unique_dates": 60,
            "brier_score": 0.40,
            "baseline_brier_score": 0.43,
            "log_loss": 0.90,
            "baseline_log_loss": 0.95,
        }
        self.evidence = {
            name: {"rolling": dict(window), "holdout": dict(window)}
            for name in self.probabilities
        }

    def evaluate(self, **changes):
        args = {
            "model_probabilities": self.probabilities,
            "model_evidence": self.evidence,
            "kickoff_at": "2026-12-26T15:00:00+00:00",
            "data_fresh": True,
            "now": NOW,
        }
        args.update(changes)
        return evaluate_high_confidence_candidate(**args)

    def test_requires_agreement_and_both_chronological_windows(self):
        result = self.evaluate()
        self.assertTrue(result["eligible"])
        self.assertEqual(result["selection"], "home_win")
        self.assertEqual(result["probability"], 0.76)

    def test_model_disagreement_is_rejected(self):
        probabilities = dict(self.probabilities)
        probabilities["elo"] = {"home_win": 0.2, "draw": 0.7, "away_win": 0.1}
        self.assertEqual(self.evaluate(model_probabilities=probabilities)["reason"], "model_selection_disagreement")

    def test_one_failed_holdout_blocks_model_support(self):
        evidence = {
            name: {"rolling": dict(value["rolling"]), "holdout": dict(value["holdout"])}
            for name, value in self.evidence.items()
        }
        evidence["elo"]["holdout"]["brier_score"] = 0.5
        self.assertEqual(self.evaluate(model_evidence=evidence)["reason"], "insufficient_validated_model_evidence")

    def test_missing_holdout_is_rejected(self):
        evidence = {
            name: {"rolling": value["rolling"]}
            for name, value in self.evidence.items()
        }
        self.assertEqual(self.evaluate(model_evidence=evidence)["reason"], "insufficient_validated_model_evidence")

    def test_future_calendar_date_can_qualify_without_fabricated_kickoff_time(self):
        result = self.evaluate(
            kickoff_at=None,
            fixture_date="2026-12-26",
            forecast_date="2026-12-25",
        )
        self.assertTrue(result["eligible"])

    def test_same_day_without_exact_kickoff_is_rejected(self):
        result = self.evaluate(
            kickoff_at=None,
            fixture_date="2026-12-25",
            forecast_date="2026-12-25",
        )
        self.assertEqual(result["reason"], "match_not_upcoming")

    def test_stale_data_is_rejected(self):
        self.assertEqual(self.evaluate(data_fresh=False)["reason"], "stale_or_unverified_fixture_data")

    def test_invalid_probability_is_rejected(self):
        probabilities = dict(self.probabilities)
        probabilities["poisson"] = {"home_win": float("nan"), "draw": 0.1, "away_win": 0.1}
        self.assertEqual(self.evaluate(model_probabilities=probabilities)["reason"], "invalid_model_probabilities")

    def test_builder_uses_fresh_provenance_and_both_evaluation_windows(self):
        window = {
            "evaluated_matches": 500,
            "evaluated_unique_dates": 60,
            "brier_score": 0.40,
            "baseline_brier_score": 0.43,
            "log_loss": 0.90,
            "baseline_log_loss": 0.95,
        }
        models = {
            "poisson": {"home_win": 0.80, "draw": 0.12, "away_win": 0.08},
            "dixon_coles": {"home_win": 0.78, "draw": 0.14, "away_win": 0.08},
            "elo": {"home_win": 0.76, "draw": 0.15, "away_win": 0.09},
            "ml_logistic": {"home_win": 0.77, "draw": 0.14, "away_win": 0.09},
        }
        forecast = {
            "match_date": "2026-12-26",
            "source_provenance": {
                "source_url": "https://openfootball.test/epl.json",
                "source_checksum": "current-checksum",
            },
            **models,
        }
        snapshot = {
            "forecast_id": "snapshot-1",
            "match_id": "fixture-1",
            "forecast_date": "2026-12-25",
            "model_version": "model-v1",
            "generated_at": "2026-12-25T08:00:00+00:00",
            "kickoff_time": "15:00",
            "competition": "Premier League",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "forecast": forecast,
        }
        evidence = {
            name: {"rolling": dict(window), "holdout": dict(window)}
            for name in models
        }
        evaluation = {
            "evaluation_id": "evaluation-builder-test",
            "evaluated_at": "2026-12-24T10:00:00+00:00",
            "report": {
                "models": {name: dict(window) for name in models},
                "holdout_validation": {
                    "models": {
                        name: dict(window) for name in models
                    }
                },
            },
        }
        sources = [{
            "source_url": "https://openfootball.test/epl.json",
            "checksum": "current-checksum",
            "fresh": True,
        }]
        result = build_high_confidence_candidates(
            [snapshot], evaluation, sources, forecast_date="2026-12-25", now=NOW
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["selection"], "home_win")
        self.assertEqual(result[0]["probability"], 0.76)
        self.assertEqual(result[0]["supporting_models"], sorted(models))

    def test_builder_returns_empty_without_fresh_sources(self):
        result = build_high_confidence_candidates(
            [], {}, [], forecast_date="2026-12-25", now=NOW
        )
        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
