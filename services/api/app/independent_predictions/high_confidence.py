"""Evidence-gated high-confidence selection, separate from core publication."""
from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Mapping


DEFAULT_POLICY = {
    "minimum_probability": 0.75,
    "minimum_models": 2,
    "minimum_evaluated_matches": 300,
    "minimum_distinct_dates": 30,
}


def _window_passes(evidence: Mapping, rules: Mapping) -> bool:
    """Require each chronological window to beat its own matched baseline."""
    try:
        count = int(evidence["evaluated_matches"])
        dates = int(evidence["evaluated_unique_dates"])
        brier = float(evidence["brier_score"])
        baseline_brier = float(evidence["baseline_brier_score"])
        log_loss = float(evidence["log_loss"])
        baseline_log_loss = float(evidence["baseline_log_loss"])
    except (KeyError, TypeError, ValueError):
        return False
    metrics = (brier, baseline_brier, log_loss, baseline_log_loss)
    if count < int(rules["minimum_evaluated_matches"]):
        return False
    if dates < int(rules["minimum_distinct_dates"]):
        return False
    if any(not isfinite(value) or value < 0 for value in metrics):
        return False
    return brier < baseline_brier and log_loss <= baseline_log_loss


def evaluate_high_confidence_candidate(
    model_probabilities: Mapping[str, Mapping[str, float]],
    model_evidence: Mapping[str, Mapping[str, Mapping]],
    *,
    kickoff_at: str,
    data_fresh: bool,
    now: datetime | None = None,
    policy: Mapping[str, float | int] | None = None,
) -> dict:
    """Qualify a shared outcome backed by both rolling and holdout evidence.

    Each model maps market outcome labels to a probability distribution. Its
    evidence must contain independent rolling and holdout chronological reports.
    """
    rules = {**DEFAULT_POLICY, **(policy or {})}
    if not data_fresh:
        return {"eligible": False, "reason": "stale_or_unverified_fixture_data"}
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")
    try:
        kickoff = datetime.fromisoformat(kickoff_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return {"eligible": False, "reason": "invalid_kickoff_timestamp"}
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        return {"eligible": False, "reason": "invalid_kickoff_timestamp"}
    if kickoff.astimezone(timezone.utc) <= current.astimezone(timezone.utc):
        return {"eligible": False, "reason": "match_not_upcoming"}
    if len(model_probabilities) < int(rules["minimum_models"]):
        return {"eligible": False, "reason": "insufficient_independent_models"}

    selected: list[tuple[str, str, float]] = []
    for model, probabilities in model_probabilities.items():
        if not isinstance(probabilities, Mapping) or not probabilities:
            return {"eligible": False, "reason": "invalid_model_probabilities"}
        values = list(probabilities.values())
        if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value) or not 0 <= value <= 1 for value in values):
            return {"eligible": False, "reason": "invalid_model_probabilities"}
        if abs(sum(values) - 1.0) > 0.02:
            return {"eligible": False, "reason": "invalid_model_probabilities"}
        maximum = max(values)
        winners = [name for name, value in probabilities.items() if value == maximum]
        if len(winners) != 1:
            return {"eligible": False, "reason": "ambiguous_model_selection"}
        selected.append((model, str(winners[0]), float(maximum)))

    selections = {selection for _, selection, _ in selected}
    if len(selections) != 1:
        return {"eligible": False, "reason": "model_selection_disagreement"}
    if min(probability for _, _, probability in selected) < float(rules["minimum_probability"]):
        return {"eligible": False, "reason": "probability_below_threshold"}

    supporting_models = []
    for model, _, _ in selected:
        evidence = model_evidence.get(model)
        if not isinstance(evidence, Mapping):
            continue
        rolling = evidence.get("rolling")
        holdout = evidence.get("holdout")
        if not isinstance(rolling, Mapping) or not isinstance(holdout, Mapping):
            continue
        if _window_passes(rolling, rules) and _window_passes(holdout, rules):
            supporting_models.append(model)

    if len(supporting_models) < int(rules["minimum_models"]):
        return {"eligible": False, "reason": "insufficient_validated_model_evidence"}
    supporting_probabilities = [p for model, _, p in selected if model in supporting_models]
    return {
        "eligible": True,
        "reason": "independent_models_agree_with_rolling_and_holdout_evidence",
        "selection": next(iter(selections)),
        "probability": min(supporting_probabilities),
        "supporting_models": sorted(supporting_models),
    }
