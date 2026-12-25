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
    return brier <= baseline_brier * 0.99 and log_loss <= baseline_log_loss


def evaluate_high_confidence_candidate(
    model_probabilities: Mapping[str, Mapping[str, float]],
    model_evidence: Mapping[str, Mapping[str, Mapping]],
    *,
    kickoff_at: str | None,
    data_fresh: bool,
    fixture_date: str | None = None,
    forecast_date: str | None = None,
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
    if kickoff_at:
        try:
            kickoff = datetime.fromisoformat(kickoff_at.replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            return {"eligible": False, "reason": "invalid_kickoff_timestamp"}
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            return {"eligible": False, "reason": "invalid_kickoff_timestamp"}
        if kickoff.astimezone(timezone.utc) <= current.astimezone(timezone.utc):
            return {"eligible": False, "reason": "match_not_upcoming"}
    else:
        try:
            fixture_day = datetime.strptime(str(fixture_date), "%Y-%m-%d").date()
            forecast_day = datetime.strptime(str(forecast_date), "%Y-%m-%d").date()
        except ValueError:
            return {"eligible": False, "reason": "invalid_kickoff_timestamp"}
        if fixture_day <= forecast_day:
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
    if not any(model in {"elo", "ml_logistic"} for model in supporting_models):
        return {"eligible": False, "reason": "insufficient_model_family_diversity"}
    supporting_probabilities = [p for model, _, p in selected if model in supporting_models]
    return {
        "eligible": True,
        "reason": "distinct_model_families_agree_with_rolling_and_holdout_evidence",
        "selection": next(iter(selections)),
        "probability": min(supporting_probabilities),
        "supporting_models": sorted(supporting_models),
    }



def build_high_confidence_candidates(
    snapshots: list[dict],
    evaluation: Mapping,
    source_health: list[Mapping],
    *,
    forecast_date: str,
    now: datetime | None = None,
    max_evaluation_age_days: int = 7,
) -> list[dict]:
    """Build isolated 1X2 selections from fresh immutable candidate snapshots.

    Uses only the existing chronological 1X2 rolling/holdout evidence. It deliberately
    does not label correct-score, BTTS or totals markets high-confidence because those
    markets do not yet have equivalent independent promotion evidence.
    """
    from datetime import date, timedelta
    import hashlib

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")
    current = current.astimezone(timezone.utc)
    try:
        target_date = date.fromisoformat(forecast_date)
        evaluated_at = datetime.fromisoformat(
            str(evaluation.get("evaluated_at", "")).replace("Z", "+00:00")
        )
    except (TypeError, ValueError):
        return []
    # SQLite CURRENT_TIMESTAMP is stored without an offset but represents UTC.
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        evaluated_at = evaluated_at.replace(tzinfo=timezone.utc)
    evaluated_at = evaluated_at.astimezone(timezone.utc)
    if evaluated_at > current or current - evaluated_at > timedelta(days=max_evaluation_age_days):
        return []

    report = evaluation.get("report")
    if not isinstance(report, Mapping):
        return []
    rolling_models = report.get("models")
    holdout_report = report.get("holdout_validation")
    holdout_models = holdout_report.get("models") if isinstance(holdout_report, Mapping) else None
    if not isinstance(rolling_models, Mapping) or not isinstance(holdout_models, Mapping):
        return []

    evidence = {
        model: {"rolling": rolling, "holdout": holdout_models.get(model)}
        for model, rolling in rolling_models.items()
        if isinstance(rolling, Mapping) and isinstance(holdout_models.get(model), Mapping)
    }
    fresh_sources = {
        item.get("source_url"): item
        for item in source_health
        if item.get("fresh") is True and item.get("source_url")
    }
    if not fresh_sources:
        return []

    selected = []
    latest_snapshots = sorted(
        snapshots,
        key=lambda item: str(item.get("generated_at") or ""),
        reverse=True,
    )
    seen_matches = set()
    for snapshot in latest_snapshots:
        if snapshot.get("forecast_date") != forecast_date:
            continue
        match_id = snapshot.get("match_id")
        if not match_id or match_id in seen_matches:
            continue
        seen_matches.add(match_id)
        forecast = snapshot.get("forecast")
        if not isinstance(forecast, Mapping):
            continue
        fixture_date = forecast.get("match_date")
        if not isinstance(fixture_date, str):
            continue
        try:
            parsed_fixture_date = date.fromisoformat(fixture_date)
        except ValueError:
            continue
        if parsed_fixture_date < target_date:
            continue

        provenance = forecast.get("source_provenance")
        if not isinstance(provenance, Mapping):
            continue
        source = fresh_sources.get(provenance.get("source_url"))
        if not source or not provenance.get("source_checksum"):
            continue
        if provenance["source_checksum"] != source.get("checksum"):
            continue

        kickoff_value = snapshot.get("kickoff_time")
        if fixture_date == forecast_date:
            try:
                kickoff = datetime.fromisoformat(str(kickoff_value).replace("Z", "+00:00"))
            except ValueError:
                continue
            if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                continue
            if kickoff.astimezone(timezone.utc) <= current:
                continue

        probabilities = {}
        for model in ("poisson", "dixon_coles", "elo", "ml_logistic"):
            result = forecast.get(model)
            if not isinstance(result, Mapping):
                continue
            try:
                values = {key: float(result[key]) for key in ("home_win", "draw", "away_win")}
            except (KeyError, TypeError, ValueError):
                continue
            probabilities[model] = values

        decision = evaluate_high_confidence_candidate(
            probabilities,
            evidence,
            kickoff_at=(
                kickoff_value if isinstance(kickoff_value, str) and "T" in kickoff_value
                else None
            ),
            data_fresh=True,
            fixture_date=fixture_date,
            forecast_date=forecast_date,
            now=current,
        )
        if not decision.get("eligible"):
            continue

        identity = "|".join((
            str(match_id), forecast_date, "high-confidence-1x2-v1",
        ))
        publication_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        home_team = str(snapshot.get("home_team") or "").strip()
        away_team = str(snapshot.get("away_team") or "").strip()
        if not home_team or not away_team or home_team.casefold() == away_team.casefold():
            continue
        selected.append({
            "publication_id": publication_id,
            "match_id": match_id,
            "forecast_date": forecast_date,
            "match_date": fixture_date,
            "kickoff_time": kickoff_value,
            "competition": snapshot.get("competition"),
            "home_team": home_team,
            "away_team": away_team,
            "selection": decision["selection"],
            "probability": decision["probability"],
            "supporting_models": decision["supporting_models"],
            "model_version": snapshot.get("model_version"),
            "evaluation_id": evaluation.get("evaluation_id"),
            "evaluation_at": evaluated_at.isoformat(),
            "generated_at": snapshot.get("generated_at"),
            "published_at": current.isoformat(),
            "source_provenance": dict(provenance),
            "publication_status": "candidate",
        })

    appearances = {}
    for item in selected:
        competition = str(item.get("competition") or "").strip().casefold()
        for team in (item["home_team"], item["away_team"]):
            key = (competition, item["match_date"], team.casefold())
            appearances[key] = appearances.get(key, 0) + 1
    selected = [
        item for item in selected
        if all(
            appearances[(str(item.get("competition") or "").strip().casefold(),
                         item["match_date"], team.casefold())] == 1
            for team in (item["home_team"], item["away_team"])
        )
    ]
    selected.sort(key=lambda item: (
        -float(item["probability"]),
        str(item["match_date"]),
        str(item.get("kickoff_time") or ""),
        str(item.get("competition") or "").casefold(),
    ))
    return selected
