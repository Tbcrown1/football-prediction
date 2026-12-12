"""Conservative promotion gates for independently evaluated forecast models.

Promotion requires rolling-origin evidence and a separate, non-overlapping later-date walk-forward holdout.
Promotion also requires 30 distinct target dates per window, 300 matched fixtures per model, at least 1% Brier improvement in both windows, and no log-loss degradation against the matched baseline. Forecast publishing remains disabled until a separately reviewed release.
"""
from __future__ import annotations

from datetime import date
from typing import Any


def evaluate_promotion_eligibility(
    backtest_report: dict[str, Any],
    *,
    holdout_report: dict[str, Any] | None = None,
    minimum_matches: int = 300,
    minimum_unique_dates: int = 30,
    minimum_brier_improvement: float = 0.01,
) -> dict[str, Any]:
    if not backtest_report.get("chronological"):
        return {"eligible": False, "promoted_model": None,
                "reason": "Backtest is not marked chronological.", "candidates": {}}
    if not backtest_report.get("same_day_results_excluded"):
        return {"eligible": False, "promoted_model": None,
                "reason": "Same-day results were not explicitly excluded.", "candidates": {}}
    if not holdout_report or not holdout_report.get("chronological"):
        return {"eligible": False, "promoted_model": None,
                "reason": "A separate chronological holdout report is required.", "candidates": {}}
    if not holdout_report.get("same_day_results_excluded"):
        return {"eligible": False, "promoted_model": None,
                "reason": "Holdout evaluation did not exclude same-day results.", "candidates": {}}

    window = backtest_report.get("evaluation_window") or {}
    rolling_start = window.get("rolling_start_date")
    rolling_end = window.get("rolling_end_date")
    window_holdout_start = window.get("holdout_start_date")
    holdout_start = holdout_report.get("holdout_start_date")
    holdout_end = holdout_report.get("holdout_end_date")
    if window_holdout_start != holdout_start:
        return {
            "eligible": False,
            "promoted_model": None,
            "reason": "Rolling and holdout reports must reference the same holdout boundary.",
            "candidates": {},
        }
    try:
        rolling_start_date = date.fromisoformat(rolling_start)
        rolling_end_date = date.fromisoformat(rolling_end)
        holdout_start_date = date.fromisoformat(holdout_start)
        holdout_end_date = date.fromisoformat(holdout_end)
    except (TypeError, ValueError):
        return {
            "eligible": False,
            "promoted_model": None,
            "reason": "Explicit rolling and holdout date windows are required.",
            "candidates": {},
        }
    if (
        rolling_start_date > rolling_end_date
        or rolling_end_date >= holdout_start_date
        or holdout_end_date < holdout_start_date
    ):
        return {
            "eligible": False,
            "promoted_model": None,
            "reason": "Rolling backtest and holdout target-date windows must be disjoint and chronological.",
            "candidates": {},
        }

    rolling_unique_dates = int(window.get("rolling_unique_dates") or 0)
    holdout_unique_dates = int(holdout_report.get("holdout_unique_dates") or 0)
    if (
        rolling_unique_dates < minimum_unique_dates
        or holdout_unique_dates < minimum_unique_dates
    ):
        return {
            "eligible": False,
            "promoted_model": None,
            "reason": (
                f"At least {minimum_unique_dates} distinct target dates are required "
                "in both rolling and holdout windows."
            ),
            "candidates": {},
        }

    rolling_baseline = backtest_report.get("baseline_brier_score")
    if rolling_baseline is None or not 0 < rolling_baseline <= 2:
        return {"eligible": False, "promoted_model": None,
                "reason": "A valid rolling baseline Brier score is required.", "candidates": {}}

    candidates: dict[str, Any] = {}
    eligible: list[tuple[float, str]] = []
    rolling_models = backtest_report.get("models", {})
    holdout_models = holdout_report.get("models", {})
    for name, metrics in rolling_models.items():
        holdout = holdout_models.get(name, {})
        rolling_count = int(metrics.get("evaluated_matches") or 0)
        holdout_count = int(holdout.get("evaluated_matches") or 0)
        rolling_model_dates = int(metrics.get("evaluated_unique_dates") or 0)
        holdout_model_dates = int(holdout.get("evaluated_unique_dates") or 0)
        rolling_brier = metrics.get("brier_score")
        rolling_log_loss = metrics.get("log_loss")
        rolling_baseline_log_loss = metrics.get("baseline_log_loss")
        rolling_candidate_baseline = metrics.get("baseline_brier_score", rolling_baseline)
        holdout_brier = holdout.get("brier_score")
        holdout_log_loss = holdout.get("log_loss")
        holdout_baseline_log_loss = holdout.get("baseline_log_loss")
        holdout_baseline = holdout.get("baseline_brier_score")
        rolling_improvement = (
            (rolling_candidate_baseline - rolling_brier) / rolling_candidate_baseline
            if rolling_brier is not None and rolling_candidate_baseline is not None
            and rolling_candidate_baseline > 0 else None
        )
        holdout_improvement = (
            (holdout_baseline - holdout_brier) / holdout_baseline
            if holdout_brier is not None and holdout_baseline is not None
            and holdout_baseline > 0 else None
        )
        passed = (
            rolling_count >= minimum_matches
            and holdout_count >= minimum_matches
            and rolling_model_dates >= minimum_unique_dates
            and holdout_model_dates >= minimum_unique_dates
            and rolling_brier is not None and rolling_log_loss is not None
            and rolling_baseline_log_loss is not None
            and holdout_brier is not None and holdout_log_loss is not None
            and holdout_baseline_log_loss is not None
            and rolling_log_loss <= rolling_baseline_log_loss
            and holdout_log_loss <= holdout_baseline_log_loss
            and rolling_improvement is not None
            and holdout_improvement is not None
            and rolling_improvement >= minimum_brier_improvement
            and holdout_improvement >= minimum_brier_improvement
        )
        candidates[name] = {
            "rolling_matches": rolling_count,
            "holdout_matches": holdout_count,
            "rolling_unique_dates": rolling_model_dates,
            "holdout_unique_dates": holdout_model_dates,
            "rolling_brier_improvement": rolling_improvement,
            "holdout_brier_improvement": holdout_improvement,
            "rolling_log_loss": rolling_log_loss,
            "rolling_baseline_log_loss": rolling_baseline_log_loss,
            "holdout_log_loss": holdout_log_loss,
            "holdout_baseline_log_loss": holdout_baseline_log_loss,
            "eligible": passed,
        }
        if passed:
            eligible.append((float(holdout_brier), name))

    if not eligible:
        return {
            "eligible": False, "promoted_model": None,
            "reason": (
                "No candidate passed both disjoint rolling and holdout sample, "
                "log-loss non-degradation, and baseline-improvement gates. "
                "Keep publishing disabled."
            ),
            "candidates": candidates,
        }
    eligible.sort()
    return {
        "eligible": True, "promoted_model": eligible[0][1],
        "reason": "Candidate passed configured rolling and chronological holdout gates.",
        "candidates": candidates,
    }
