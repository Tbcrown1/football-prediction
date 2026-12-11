"""Evaluate stored factual match history and persist model-governance results.

Run from services/api:
    python -m app.jobs.evaluate_models
"""
from __future__ import annotations

import logging

from app.forecasting import chronological_backtest, chronological_holdout_backtest
from app.model_governance import evaluate_promotion_eligibility
from app.storage import connect, initialize, load_matches, save_model_evaluation

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("football-model-evaluation")


def run() -> dict:
    connection = connect()
    initialize(connection)
    try:
        matches = load_matches(connection)
        completed_count = sum(
            1 for match in matches
            if match["home_goals"] is not None and match["away_goals"] is not None
        )
        report = chronological_backtest(matches)
        holdout = chronological_holdout_backtest(matches)
        report["holdout_validation"] = holdout
        governance = evaluate_promotion_eligibility(report, holdout_report=holdout)
        save_model_evaluation(connection, completed_count, report, governance)
        result = {
            "stored_matches": len(matches),
            "completed_matches": completed_count,
            "evaluation": report,
            "holdout_validation": holdout,
            "governance": governance,
            "publishing_enabled": False,
        }
        logger.info("Model evaluation completed: %s", result)
        return result
    finally:
        connection.close()


if __name__ == "__main__":
    print(run())
