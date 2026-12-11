"""Conservative promotion gates for independently evaluated forecast models.

A model is not promoted merely because it exists or has a lower metric on a tiny
sample. This module requires a minimum chronological evaluation sample and
improvement over the historical-frequency baseline. It intentionally returns
no promoted model when evidence is insufficient.
"""
from __future__ import annotations

from typing import Any


def evaluate_promotion_eligibility(
    backtest_report: dict[str, Any],
    *,
    minimum_matches: int = 300,
    minimum_brier_improvement: float = 0.01,
) -> dict[str, Any]:
    if not backtest_report.get("chronological"):
        return {
            "eligible": False,
            "promoted_model": None,
            "reason": "Backtest is not marked chronological.",
            "candidates": {},
        }
    if not backtest_report.get("same_day_results_excluded"):
        return {
            "eligible": False,
            "promoted_model": None,
            "reason": "Same-day results were not explicitly excluded.",
            "candidates": {},
        }

    baseline = backtest_report.get("baseline_brier_score")
    if baseline is None or baseline <= 0:
        return {
            "eligible": False,
            "promoted_model": None,
            "reason": "A valid baseline Brier score is required.",
            "candidates": {},
        }

    candidates: dict[str, Any] = {}
    eligible: list[tuple[float, str]] = []
    for name, metrics in backtest_report.get("models", {}).items():
        count = int(metrics.get("evaluated_matches") or 0)
        brier = metrics.get("brier_score")
        log_loss = metrics.get("log_loss")
        candidate_baseline = metrics.get("baseline_brier_score", baseline)
        improvement = (
            (candidate_baseline - brier) / candidate_baseline
            if brier is not None and candidate_baseline is not None and candidate_baseline > 0
            else None
        )
        passed = (
            count >= minimum_matches
            and brier is not None
            and log_loss is not None
            and improvement is not None
            and improvement >= minimum_brier_improvement
        )
        candidates[name] = {
            "evaluated_matches": count,
            "brier_improvement_over_baseline": improvement,
            "eligible": passed,
        }
        if passed:
            eligible.append((float(brier), name))

    if not eligible:
        return {
            "eligible": False,
            "promoted_model": None,
            "reason": (
                "No candidate met the minimum sample and baseline-improvement "
                "requirements. Keep publishing disabled."
            ),
            "candidates": candidates,
        }

    eligible.sort()
    return {
        "eligible": True,
        "promoted_model": eligible[0][1],
        "reason": "Candidate passed configured chronological evaluation gates.",
        "candidates": candidates,
    }
