"""Leakage-aware independent model forecasts and chronological evaluation.

No third-party prediction feeds are used. All features are derived from factual
completed matches strictly before the target fixture date.
"""
from __future__ import annotations

from math import isfinite, log, sqrt
from typing import Any, Iterable

from app.models.poisson import (
    score_matrix, summarize_market_probabilities, most_likely_score,
)
from app.models.dixon_coles import apply_correction
from app.models.elo import outcome_probabilities as elo_outcome_probabilities
from app.models.ml_outcome import fit_model as fit_ml_model, predict_probabilities as ml_probabilities
from app.models.advanced import decay_matrix, fit_decay_dixon_coles, margin_elo

MODEL_FAMILIES = (
    "poisson", "dixon_coles", "elo", "ml_logistic",
    "dixon_coles_decay", "elo_margin", "ensemble",
)
SCORE_FAMILIES = ("poisson", "dixon_coles", "dixon_coles_decay")
ENSEMBLE_MEMBERS = ("dixon_coles", "dixon_coles_decay", "elo_margin", "ml_logistic")
OUTCOMES = ("home_win", "draw", "away_win")
MODEL_VERSION = "candidates-0.5"


def ensemble_probabilities(models: dict[str, Any]) -> dict[str, float] | None:
    """Equal-weight average; needs at least three members."""
    members = [models[name] for name in ENSEMBLE_MEMBERS if models.get(name)]
    if len(members) < 3:
        return None
    return {key: sum(m[key] for m in members) / len(members) for key in OUTCOMES}


def _value(row: Any, key: str):
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        return getattr(row, key, None)


def completed_before(
    history: Iterable[Any], competition: str, before_date: str
) -> list[Any]:
    """Only include completed matches strictly earlier than the target date."""
    return [
        row for row in history
        if _value(row, "competition") == competition
        and _value(row, "match_date") < before_date
        and _value(row, "home_goals") is not None
        and _value(row, "away_goals") is not None
    ]


def _shrunk_average(values: list[int], prior_mean: float, prior_matches: float) -> float:
    return (sum(values) + prior_mean * prior_matches) / (len(values) + prior_matches)


def estimate_goal_rates(
    fixture: Any,
    history: Iterable[Any],
    *,
    min_team_matches: int = 5,
    prior_matches: float = 5.0,
) -> tuple[float, float] | None:
    """Estimate expected goals using only earlier matches in the same league."""
    competition = _value(fixture, "competition")
    match_date = _value(fixture, "match_date")
    home = _value(fixture, "home_team")
    away = _value(fixture, "away_team")
    if not all((competition, match_date, home, away)):
        return None

    prior = completed_before(history, competition, match_date)
    if len(prior) < min_team_matches * 2:
        return None

    league_home = sum(int(_value(m, "home_goals")) for m in prior) / len(prior)
    league_away = sum(int(_value(m, "away_goals")) for m in prior) / len(prior)
    if league_home <= 0 or league_away <= 0:
        return None

    home_at_home = [m for m in prior if _value(m, "home_team") == home]
    away_away = [m for m in prior if _value(m, "away_team") == away]
    if len(home_at_home) < min_team_matches or len(away_away) < min_team_matches:
        return None

    home_attack = _shrunk_average(
        [int(_value(m, "home_goals")) for m in home_at_home], league_home, prior_matches
    )
    home_defence = _shrunk_average(
        [int(_value(m, "away_goals")) for m in home_at_home], league_away, prior_matches
    )
    away_attack = _shrunk_average(
        [int(_value(m, "away_goals")) for m in away_away], league_away, prior_matches
    )
    away_defence = _shrunk_average(
        [int(_value(m, "home_goals")) for m in away_away], league_home, prior_matches
    )

    expected_home = home_attack * away_defence / league_home
    expected_away = away_attack * home_defence / league_away
    return max(0.05, expected_home), max(0.05, expected_away)


def _forecast_from_matrix(matrix: list[dict[str, Any]]) -> dict[str, Any]:
    markets = summarize_market_probabilities(matrix)
    top_score = most_likely_score(matrix)
    return {
        "home_win": markets["home_win"],
        "draw": markets["draw"],
        "away_win": markets["away_win"],
        "btts_yes": markets["btts_yes"],
        "over_2_5": markets["over_2_5"],
        "most_likely_score": f'{top_score["home_goals"]}-{top_score["away_goals"]}',
        "score_probability": top_score["probability"],
        "score_probabilities": matrix,
    }


def forecast_fixture(
    fixture: Any,
    history: Iterable[Any],
    *,
    min_team_matches: int = 5,
    dixon_coles_rho: float = -0.08,
    ml_model: dict[str, Any] | None = None,
    fit_ml: bool = False,
    decay_model: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Generate separate Poisson, Dixon-Coles, Elo and optional ML outputs."""
    rows = list(history)
    rates = estimate_goal_rates(
        fixture, rows, min_team_matches=min_team_matches
    )
    if rates is None:
        return None

    home_rate, away_rate = rates
    poisson_matrix = score_matrix(home_rate, away_rate, max_goals=8)
    dc_matrix = apply_correction(
        poisson_matrix, home_rate, away_rate, dixon_coles_rho
    )
    poisson = _forecast_from_matrix(poisson_matrix)
    dixon_coles = _forecast_from_matrix(dc_matrix)
    elo = elo_outcome_probabilities(fixture, rows)
    candidate_ml_model = (
        fit_ml_model(rows, _value(fixture, "competition")) if fit_ml else ml_model
    )
    ml = ml_probabilities(fixture, rows, candidate_ml_model)

    decay = None
    fitted = decay_matrix(fixture, decay_model)
    if fitted is not None:
        decay = _forecast_from_matrix(fitted[2])
        decay["expected_home_goals"], decay["expected_away_goals"] = fitted[0], fitted[1]
    elo_margin = margin_elo(fixture, rows)
    ensemble = ensemble_probabilities({
        "dixon_coles": dixon_coles, "dixon_coles_decay": decay,
        "elo_margin": elo_margin, "ml_logistic": ml,
    })

    return {
        "fixture_id": _value(fixture, "match_id"),
        "competition": _value(fixture, "competition"),
        "match_date": _value(fixture, "match_date"),
        "home_team": _value(fixture, "home_team"),
        "away_team": _value(fixture, "away_team"),
        "expected_home_goals": home_rate,
        "expected_away_goals": away_rate,
        "poisson": poisson,
        "dixon_coles": dixon_coles,
        "elo": elo,
        "ml_logistic": ml,
        "dixon_coles_decay": decay,
        "elo_margin": elo_margin,
        "ensemble": ensemble,
        # The public-facing baseline remains explicitly Poisson until weights
        # are learned and validated on a separate chronological calibration set.
        "model_version": MODEL_VERSION,
    }


def _actual_score_probability(
    model: dict[str, Any],
    actual_home: int,
    actual_away: int,
) -> float:
    """Return the archived matrix probability for the observed exact score."""
    for row in model.get("score_probabilities", []):
        if (
            row.get("home_goals") == actual_home
            and row.get("away_goals") == actual_away
        ):
            probability = row.get("probability")
            if isinstance(probability, (int, float)) and isfinite(probability):
                return max(0.0, min(1.0, float(probability)))
    return 0.0


def _outcome_index(home_goals: int, away_goals: int) -> int:
    return 0 if home_goals > away_goals else 1 if home_goals == away_goals else 2


def _brier(probabilities: list[float], actual: int) -> float:
    return sum((p - (1.0 if i == actual else 0.0)) ** 2 for i, p in enumerate(probabilities))


def chronological_backtest(
    matches: Iterable[Any], *, min_team_matches: int = 5
) -> dict[str, Any]:
    """Rolling-origin model comparison with same-day results excluded."""
    rows = list(matches)
    completed = [
        row for row in rows
        if _value(row, "home_goals") is not None and _value(row, "away_goals") is not None
    ]
    completed.sort(key=lambda row: (
        _value(row, "match_date"), _value(row, "competition"),
        _value(row, "home_team"), _value(row, "away_team")
    ))

    model_scores: dict[str, dict[str, Any]] = {
        name: {
            "brier": [],
            "log_loss": [],
            "baseline_brier": [],
            "baseline_log_loss": [],
            "score_log_loss": [],
            "actual_score_probability": [],
            "exact_hits": 0,
            "score_rows": 0,
            "target_dates": set(),
        }
        for name in MODEL_FAMILIES
    }
    baseline_brier: list[float] = []
    expected_home_errors: list[float] = []
    expected_away_errors: list[float] = []
    ml_model_cache: dict[tuple[str, str], dict[str, Any] | None] = {}
    decay_cache: dict[tuple[str, str], dict[str, Any] | None] = {}

    for target in completed:
        competition = _value(target, "competition")
        target_date = _value(target, "match_date")
        history = completed_before(rows, competition, target_date)
        # Refit monthly; a model fitted on the month's first date never
        # contains a result dated on or after any later target.
        decay_key = (competition, target_date[:7])
        if decay_key not in decay_cache:
            decay_cache[decay_key] = fit_decay_dixon_coles(
                history, competition, as_of=target_date
            )
        forecast = forecast_fixture(
            target, history, min_team_matches=min_team_matches,
            decay_model=decay_cache[decay_key],
        )
        if forecast is None:
            continue

        actual_home = int(_value(target, "home_goals"))
        actual_away = int(_value(target, "away_goals"))
        actual = _outcome_index(actual_home, actual_away)
        expected_home = forecast.get("expected_home_goals")
        expected_away = forecast.get("expected_away_goals")
        if (
            isinstance(expected_home, (int, float))
            and isfinite(expected_home)
            and isinstance(expected_away, (int, float))
            and isfinite(expected_away)
        ):
            expected_home_errors.append(abs(float(expected_home) - actual_home))
            expected_away_errors.append(abs(float(expected_away) - actual_away))

        prior_outcomes = [
            _outcome_index(int(_value(m, "home_goals")), int(_value(m, "away_goals")))
            for m in history
        ]
        counts = [prior_outcomes.count(i) for i in range(3)]
        baseline_total = sum(counts) + 3.0
        baseline = [(count + 1.0) / baseline_total for count in counts]
        baseline_brier.append(_brier(baseline, actual))
        baseline_log_loss = -log(max(baseline[actual], 1e-15))

        for name in ("poisson", "dixon_coles"):
            model = forecast[name]
            probs = [model["home_win"], model["draw"], model["away_win"]]
            metrics = model_scores[name]
            metrics["target_dates"].add(target_date)
            metrics["brier"].append(_brier(probs, actual))
            metrics["log_loss"].append(-log(max(probs[actual], 1e-15)))
            metrics["baseline_brier"].append(_brier(baseline, actual))
            metrics["baseline_log_loss"].append(baseline_log_loss)
            metrics["exact_hits"] += (
                model["most_likely_score"] == f"{actual_home}-{actual_away}"
            )
            actual_score_probability = _actual_score_probability(
                model, actual_home, actual_away
            )
            metrics["actual_score_probability"].append(actual_score_probability)
            metrics["score_log_loss"].append(
                -log(max(actual_score_probability, 1e-15))
            )
            metrics["score_rows"] += 1

        elo = forecast["elo"]
        if elo is not None:
            probs = [elo["home_win"], elo["draw"], elo["away_win"]]
            metrics = model_scores["elo"]
            metrics["target_dates"].add(target_date)
            metrics["brier"].append(_brier(probs, actual))
            metrics["log_loss"].append(-log(max(probs[actual], 1e-15)))
            metrics["baseline_brier"].append(_brier(baseline, actual))
            metrics["baseline_log_loss"].append(baseline_log_loss)
            metrics["score_rows"] += 1

        # Fit once per competition/month on the first observed fixture date in
        # that month. Later fixtures use this frozen model but their feature
        # vectors may include earlier completed results from the same month.
        cache_key = (competition, target_date[:7])
        if cache_key not in ml_model_cache:
            ml_model_cache[cache_key] = fit_ml_model(history, competition)
        ml = ml_probabilities(target, history, ml_model_cache[cache_key])
        if ml is not None:
            probs = [ml["home_win"], ml["draw"], ml["away_win"]]
            metrics = model_scores["ml_logistic"]
            metrics["target_dates"].add(target_date)
            metrics["brier"].append(_brier(probs, actual))
            metrics["log_loss"].append(-log(max(probs[actual], 1e-15)))
            metrics["baseline_brier"].append(_brier(baseline, actual))
            metrics["baseline_log_loss"].append(baseline_log_loss)
            metrics["score_rows"] += 1

        ensemble = ensemble_probabilities({**forecast, "ml_logistic": ml})
        for name, model in (
            ("dixon_coles_decay", forecast["dixon_coles_decay"]),
            ("elo_margin", forecast["elo_margin"]),
            ("ensemble", ensemble),
        ):
            if model is None:
                continue
            probs = [model[key] for key in OUTCOMES]
            metrics = model_scores[name]
            metrics["target_dates"].add(target_date)
            metrics["brier"].append(_brier(probs, actual))
            metrics["log_loss"].append(-log(max(probs[actual], 1e-15)))
            metrics["baseline_brier"].append(_brier(baseline, actual))
            metrics["baseline_log_loss"].append(baseline_log_loss)
            metrics["score_rows"] += 1

    report: dict[str, Any] = {
        "chronological": True,
        "same_day_results_excluded": True,
        "models": {},
        "baseline_brier_score": (
            sum(baseline_brier) / len(baseline_brier) if baseline_brier else None
        ),
    }
    for name, metrics in model_scores.items():
        count = len(metrics["brier"])
        report["models"][name] = {
            "evaluated_matches": count,
            "evaluated_unique_dates": len(metrics["target_dates"]),
            "brier_score": sum(metrics["brier"]) / count if count else None,
            "baseline_brier_score": (
                sum(metrics["baseline_brier"]) / len(metrics["baseline_brier"])
                if metrics["baseline_brier"] else None
            ),
            "log_loss": sum(metrics["log_loss"]) / count if count else None,
            "baseline_log_loss": (
                sum(metrics["baseline_log_loss"]) / len(metrics["baseline_log_loss"])
                if metrics["baseline_log_loss"] else None
            ),
            "exact_score_hits": metrics["exact_hits"] if name in SCORE_FAMILIES else None,
            "exact_score_hit_rate": (
                metrics["exact_hits"] / metrics["score_rows"]
                if name in SCORE_FAMILIES and metrics["score_rows"] else None
            ),
            "score_log_loss": (
                sum(metrics["score_log_loss"]) / len(metrics["score_log_loss"])
                if metrics["score_log_loss"] else None
            ),
            "mean_actual_score_probability": (
                sum(metrics["actual_score_probability"]) / len(metrics["actual_score_probability"])
                if metrics["actual_score_probability"] else None
            ),
        }
    report["expected_goals"] = {
        "evaluated_matches": len(expected_home_errors),
        "home_mae": (
            sum(expected_home_errors) / len(expected_home_errors)
            if expected_home_errors else None
        ),
        "away_mae": (
            sum(expected_away_errors) / len(expected_away_errors)
            if expected_away_errors else None
        ),
    }
    report["model_version"] = "candidate-comparison-0.3"
    return report


def _daily_top_picks(
    picks: list[tuple[str, float, bool]], *, limit: int = 10, minimum: float = 0.5
) -> dict[str, Any]:
    """How the public selection rule would have done on the holdout dates."""
    by_date: dict[str, list[tuple[float, bool]]] = {}
    for day, confidence, hit in picks:
        if confidence >= minimum:
            by_date.setdefault(day, []).append((confidence, hit))
    chosen = [
        item for day in by_date.values()
        for item in sorted(day, key=lambda value: value[0], reverse=True)[:limit]
    ]
    return {
        "picks": len(chosen),
        "match_dates": len(by_date),
        "hit_rate": sum(hit for _, hit in chosen) / len(chosen) if chosen else None,
        "mean_confidence": sum(c for c, _ in chosen) / len(chosen) if chosen else None,
        "minimum_confidence": minimum,
    }


def chronological_holdout_backtest(
    matches: Iterable[Any], *, min_team_matches: int = 5,
    train_fraction: float = 0.8, calibration_bins: int = 10,
) -> dict[str, Any]:
    """Evaluate only the final chronological date segment, using earlier results.

    The holdout boundary is selected by unique match dates, never by shuffled
    rows. All matches on a date belong to the same side of the boundary.
    Calibration is reported one-vs-rest for each 1X2 outcome.
    """
    if not 0.5 <= train_fraction < 1.0:
        raise ValueError("train_fraction must be at least 0.5 and below 1.0")
    if calibration_bins < 2:
        raise ValueError("calibration_bins must be at least 2")

    rows = list(matches)
    completed = [
        row for row in rows
        if _value(row, "home_goals") is not None
        and _value(row, "away_goals") is not None
        and _value(row, "match_date")
    ]
    dates = sorted({_value(row, "match_date") for row in completed})
    if len(dates) < 2:
        return {
            "chronological": True, "holdout_start_date": None,
            "holdout_matches": 0, "models": {},
            "reason": "At least two distinct completed match dates are required.",
        }
    split_index = min(len(dates) - 1, max(1, int(len(dates) * train_fraction)))
    holdout_start = dates[split_index]
    holdout_targets = [
        row for row in completed
        if _value(row, "match_date") >= holdout_start
    ]
    holdout_end = max(
        (_value(row, "match_date") for row in holdout_targets),
        default=None,
    )
    outcomes = ("home_win", "draw", "away_win")
    model_names = MODEL_FAMILIES
    picks: dict[str, list[tuple[str, float, bool]]] = {name: [] for name in model_names}
    holdout_decay_cache: dict[tuple[str, str], dict[str, Any] | None] = {}
    scored: dict[str, dict[str, Any]] = {
        name: {
            "brier": [],
            "log_loss": [],
            "score_log_loss": [],
            "actual_score_probability": [],
            "exact_hits": 0,
            "outcome_hits": 0,
            "target_dates": set(),
            "calibration": {key: [] for key in outcomes},
        }
        for name in model_names
    }
    baseline_scores: dict[str, list[float]] = {name: [] for name in model_names}
    baseline_log_losses: dict[str, list[float]] = {name: [] for name in model_names}
    expected_home_errors: list[float] = []
    expected_away_errors: list[float] = []
    holdout_ml_model_cache: dict[tuple[str, str], dict[str, Any] | None] = {}
    evaluated = 0

    for target in completed:
        target_date = _value(target, "match_date")
        if target_date < holdout_start:
            continue
        competition = _value(target, "competition")
        history = completed_before(rows, competition, target_date)
        decay_key = (competition, target_date[:7])
        if decay_key not in holdout_decay_cache:
            holdout_decay_cache[decay_key] = fit_decay_dixon_coles(
                history, competition, as_of=target_date
            )
        forecast = forecast_fixture(
            target, history, min_team_matches=min_team_matches,
            decay_model=holdout_decay_cache[decay_key],
        )
        if forecast is None:
            continue
        # Retrain the holdout ML candidate once per competition/month. Feature
        # vectors still use each target's strictly prior history.
        cache_key = (competition, target_date[:7])
        if cache_key not in holdout_ml_model_cache:
            holdout_ml_model_cache[cache_key] = fit_ml_model(history, competition)
        holdout_ml = ml_probabilities(
            target,
            history,
            holdout_ml_model_cache[cache_key],
        )
        actual_home, actual_away = int(_value(target, "home_goals")), int(_value(target, "away_goals"))
        actual_idx = _outcome_index(actual_home, actual_away)
        expected_home = forecast.get("expected_home_goals")
        expected_away = forecast.get("expected_away_goals")
        if (
            isinstance(expected_home, (int, float))
            and isfinite(expected_home)
            and isinstance(expected_away, (int, float))
            and isfinite(expected_away)
        ):
            expected_home_errors.append(abs(float(expected_home) - actual_home))
            expected_away_errors.append(abs(float(expected_away) - actual_away))
        actual_key = outcomes[actual_idx]
        prior_idx = [
            _outcome_index(int(_value(row, "home_goals")), int(_value(row, "away_goals")))
            for row in history
        ]
        counts = [prior_idx.count(i) for i in range(3)]
        denom = sum(counts) + 3.0
        baseline = [(count + 1.0) / denom for count in counts]
        baseline_log_loss = -log(max(baseline[actual_idx], 1e-15))
        evaluated += 1

        blended = ensemble_probabilities({**forecast, "ml_logistic": holdout_ml})
        for name in model_names:
            model = (
                holdout_ml if name == "ml_logistic"
                else blended if name == "ensemble"
                else forecast.get(name)
            )
            if not model:
                continue
            probs = [float(model[key]) for key in outcomes]
            if any(not 0 <= p <= 1 for p in probs) or abs(sum(probs) - 1.0) > 1e-6:
                continue
            metrics = scored[name]
            metrics["target_dates"].add(target_date)
            metrics["brier"].append(_brier(probs, actual_idx))
            metrics["log_loss"].append(-log(max(probs[actual_idx], 1e-15)))
            metrics["outcome_hits"] += max(range(3), key=lambda i: probs[i]) == actual_idx
            baseline_scores[name].append(_brier(baseline, actual_idx))
            baseline_log_losses[name].append(baseline_log_loss)
            picks[name].append((
                target_date, max(probs),
                max(range(3), key=lambda i: probs[i]) == actual_idx,
            ))
            if name in SCORE_FAMILIES:
                metrics["exact_hits"] += model["most_likely_score"] == f"{actual_home}-{actual_away}"
                actual_score_probability = _actual_score_probability(
                    model, actual_home, actual_away
                )
                metrics["actual_score_probability"].append(actual_score_probability)
                metrics["score_log_loss"].append(
                    -log(max(actual_score_probability, 1e-15))
                )
            for index, key in enumerate(outcomes):
                metrics["calibration"][key].append((probs[index], 1.0 if index == actual_idx else 0.0))

    report_models = {}
    for name, metrics in scored.items():
        count = len(metrics["brier"])
        calibration = {}
        ece_values = []
        for outcome, pairs in metrics["calibration"].items():
            bins = []
            weighted_error = 0.0
            for bin_index in range(calibration_bins):
                lower = bin_index / calibration_bins
                upper = (bin_index + 1) / calibration_bins
                selected = [pair for pair in pairs if lower <= pair[0] < upper or
                            (bin_index == calibration_bins - 1 and pair[0] == 1.0)]
                if not selected:
                    continue
                mean_pred = sum(pair[0] for pair in selected) / len(selected)
                observed = sum(pair[1] for pair in selected) / len(selected)
                weight = len(selected) / len(pairs) if pairs else 0.0
                weighted_error += weight * abs(mean_pred - observed)
                bins.append({"lower": lower, "upper": upper,
                             "count": len(selected), "mean_predicted": mean_pred,
                             "observed_frequency": observed})
            calibration[outcome] = {"bins": bins, "expected_calibration_error": weighted_error}
            if pairs:
                ece_values.append(weighted_error)
        report_models[name] = {
            "evaluated_matches": count,
            "evaluated_unique_dates": len(metrics["target_dates"]),
            "brier_score": sum(metrics["brier"]) / count if count else None,
            "log_loss": sum(metrics["log_loss"]) / count if count else None,
            "baseline_brier_score": (
                sum(baseline_scores[name]) / len(baseline_scores[name])
                if baseline_scores[name] else None
            ),
            "baseline_log_loss": (
                sum(baseline_log_losses[name]) / len(baseline_log_losses[name])
                if baseline_log_losses[name] else None
            ),
            "exact_score_hits": metrics["exact_hits"] if name in SCORE_FAMILIES else None,
            "exact_score_hit_rate": metrics["exact_hits"] / count if count and name in SCORE_FAMILIES else None,
            "score_log_loss": (
                sum(metrics["score_log_loss"]) / len(metrics["score_log_loss"])
                if metrics["score_log_loss"] else None
            ),
            "mean_actual_score_probability": (
                sum(metrics["actual_score_probability"]) / len(metrics["actual_score_probability"])
                if metrics["actual_score_probability"] else None
            ),
            "outcome_accuracy": metrics["outcome_hits"] / count if count else None,
            "daily_top_picks": _daily_top_picks(picks[name]),
            "calibration": calibration,
            "mean_expected_calibration_error": sum(ece_values) / len(ece_values) if ece_values else None,
        }
    return {
        "chronological": True,
        "same_day_results_excluded": True,
        "holdout_start_date": holdout_start,
        "holdout_end_date": holdout_end,
        "holdout_target_match_count": len(holdout_targets),
        "holdout_unique_dates": len({
            _value(row, "match_date") for row in holdout_targets
        }),
        "holdout_matches": evaluated,
        "evaluation_method": "walk_forward_chronological_holdout",
        "train_fraction_by_unique_date": train_fraction,
        "calibration_bins": calibration_bins,
        "models": report_models,
        "expected_goals": {
            "evaluated_matches": len(expected_home_errors),
            "home_mae": (
                sum(expected_home_errors) / len(expected_home_errors)
                if expected_home_errors else None
            ),
            "away_mae": (
                sum(expected_away_errors) / len(expected_away_errors)
                if expected_away_errors else None
            ),
        },
        "note": (
            "Each holdout forecast uses only completed results strictly before its target date. "
            "Earlier holdout dates may enter later target features; the ML candidate retrains monthly. "
            "the rolling-backtest target dates are a separate, earlier window."
        ),
    }
