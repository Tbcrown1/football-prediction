
"""Evaluate trusted factual match history and persist model-governance results.

Run from services/api:
    python -m app.jobs.evaluate_models
"""
from __future__ import annotations

import logging

from app.data_quality import unique_completed_history
from app.forecasting import MODEL_VERSION, chronological_backtest, chronological_holdout_backtest
from app.model_governance import evaluate_promotion_eligibility
from app.storage import connect, initialize, load_matches, save_model_evaluation

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("football-model-evaluation")


def run() -> dict:
    connection = connect()
    initialize(connection)
    try:
        matches = load_matches(connection)

        raw_completed_count = sum(
            1 for match in matches
            if match["home_goals"] is not None
            and match["away_goals"] is not None
        )

        # Use the same trusted-history cleaning process as forecast generation.
        history = unique_completed_history(matches)
        trusted_completed_count = len(history)
        excluded_completed_count = max(
            0, raw_completed_count - trusted_completed_count
        )

        # Establish the later walk-forward holdout first, then exclude its
        # entire target-date segment from the rolling backtest target set.
        holdout = chronological_holdout_backtest(history)
        holdout_start = holdout.get("holdout_start_date")
        rolling_history = (
            [
                match for match in history
                if match.get("match_date") < holdout_start
            ]
            if holdout_start else []
        )
        rolling_dates = sorted({
            match["match_date"] for match in rolling_history
            if match.get("match_date")
        })

        report = chronological_backtest(rolling_history)
        report["evaluation_window"] = {
            "rolling_start_date": rolling_dates[0] if rolling_dates else None,
            "rolling_end_date": rolling_dates[-1] if rolling_dates else None,
            "rolling_unique_dates": len(rolling_dates),
            "holdout_start_date": holdout_start,
            "rolling_completed_match_count": len(rolling_history),
        }

        report["data_quality"] = {
            "stored_matches": len(matches),
            "raw_completed_matches": raw_completed_count,
            "trusted_completed_matches": trusted_completed_count,
            "excluded_completed_matches": excluded_completed_count,
            "rolling_backtest_completed_matches": len(rolling_history),
        }

        report["holdout_validation"] = holdout
        report["candidate_set"] = MODEL_VERSION
        governance = evaluate_promotion_eligibility(
            report, holdout_report=holdout
        )

        save_model_evaluation(
            connection, trusted_completed_count, report, governance
        )

        result = {
            "stored_matches": len(matches),
            "raw_completed_matches": raw_completed_count,
            "trusted_completed_matches": trusted_completed_count,
            "excluded_completed_matches": excluded_completed_count,
            "evaluation": report,
            "holdout_validation": holdout,
            "governance": governance,
            "publication_stage": "not_run_by_model_evaluation",
        }

        logger.info("Model evaluation completed: %s", result)
        return result
    finally:
        connection.close()


if __name__ == "__main__":
    print(run())
