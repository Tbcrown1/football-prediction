"""Leakage-aware independent model forecasts and chronological evaluation.

No third-party prediction feeds are used. All features are derived from factual
completed matches strictly before the target fixture date.
"""
from __future__ import annotations

from math import log
from typing import Any, Iterable

from app.models.poisson import (
    score_matrix, summarize_market_probabilities, most_likely_score,
)
from app.models.dixon_coles import apply_correction
from app.models.elo import outcome_probabilities as elo_outcome_probabilities
from app.models.ml_outcome import fit_model as fit_ml_model, predict_probabilities as ml_probabilities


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
) -> dict[str, Any] | None:
    """Generate separate Poisson, Dixon-Coles and Elo model outputs."""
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
        # The public-facing baseline remains explicitly Poisson until weights
        # are learned and validated on a separate chronological calibration set.
        "model_version": "poisson-dixon-coles-elo-candidates-0.2",
    }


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
        name: {"brier": [], "log_loss": [], "baseline_brier": [], "exact_hits": 0, "score_rows": 0}
        for name in ("poisson", "dixon_coles", "elo", "ml_logistic")
    }
    baseline_brier: list[float] = []
    ml_model_cache: dict[tuple[str, str], dict[str, Any] | None] = {}

    for target in completed:
        competition = _value(target, "competition")
        target_date = _value(target, "match_date")
        history = completed_before(rows, competition, target_date)
        forecast = forecast_fixture(
            target, history, min_team_matches=min_team_matches
        )
        if forecast is None:
            continue

        actual_home = int(_value(target, "home_goals"))
        actual_away = int(_value(target, "away_goals"))
        actual = _outcome_index(actual_home, actual_away)

        prior_outcomes = [
            _outcome_index(int(_value(m, "home_goals")), int(_value(m, "away_goals")))
            for m in history
        ]
        counts = [prior_outcomes.count(i) for i in range(3)]
        baseline_total = sum(counts) + 3.0
        baseline = [(count + 1.0) / baseline_total for count in counts]
        baseline_brier.append(_brier(baseline, actual))

        for name in ("poisson", "dixon_coles"):
            model = forecast[name]
            probs = [model["home_win"], model["draw"], model["away_win"]]
            metrics = model_scores[name]
            metrics["brier"].append(_brier(probs, actual))
            metrics["log_loss"].append(-log(max(probs[actual], 1e-15)))
            metrics["baseline_brier"].append(_brier(baseline, actual))
            metrics["exact_hits"] += (
                model["most_likely_score"] == f"{actual_home}-{actual_away}"
            )
            metrics["score_rows"] += 1

        elo = forecast["elo"]
        if elo is not None:
            probs = [elo["home_win"], elo["draw"], elo["away_win"]]
            metrics = model_scores["elo"]
            metrics["brier"].append(_brier(probs, actual))
            metrics["log_loss"].append(-log(max(probs[actual], 1e-15)))
            metrics["baseline_brier"].append(_brier(baseline, actual))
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
            metrics["brier"].append(_brier(probs, actual))
            metrics["log_loss"].append(-log(max(probs[actual], 1e-15)))
            metrics["baseline_brier"].append(_brier(baseline, actual))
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
            "brier_score": sum(metrics["brier"]) / count if count else None,
            "baseline_brier_score": (
                sum(metrics["baseline_brier"]) / len(metrics["baseline_brier"])
                if metrics["baseline_brier"] else None
            ),
            "log_loss": sum(metrics["log_loss"]) / count if count else None,
            "exact_score_hits": metrics["exact_hits"] if name in ("poisson", "dixon_coles") else None,
            "exact_score_hit_rate": (
                metrics["exact_hits"] / metrics["score_rows"]
                if name in ("poisson", "dixon_coles") and metrics["score_rows"] else None
            ),
        }
    report["model_version"] = "candidate-comparison-0.3"
    return report
