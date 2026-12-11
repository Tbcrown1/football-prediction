"""Leakage-aware baseline forecasting and chronological evaluation.

The baseline estimates team attack/defence rates from completed matches strictly
before the target fixture date. It is an initial statistical model, not yet a
validated ensemble or a claim of predictive accuracy.
"""
from __future__ import annotations

from math import log
from typing import Any, Iterable

from app.models.poisson import score_matrix, summarize_market_probabilities, most_likely_score


def _value(row: Any, key: str):
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        return getattr(row, key, None)


def completed_before(
    history: Iterable[Any], competition: str, before_date: str
) -> list[Any]:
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


def forecast_fixture(
    fixture: Any,
    history: Iterable[Any],
    *,
    min_team_matches: int = 5,
) -> dict[str, Any] | None:
    rates = estimate_goal_rates(
        fixture, history, min_team_matches=min_team_matches
    )
    if rates is None:
        return None
    home_rate, away_rate = rates
    matrix = score_matrix(home_rate, away_rate, max_goals=8)
    markets = summarize_market_probabilities(matrix)
    top_score = most_likely_score(matrix)
    return {
        "fixture_id": _value(fixture, "match_id"),
        "competition": _value(fixture, "competition"),
        "match_date": _value(fixture, "match_date"),
        "home_team": _value(fixture, "home_team"),
        "away_team": _value(fixture, "away_team"),
        "expected_home_goals": home_rate,
        "expected_away_goals": away_rate,
        "home_win": markets["home_win"],
        "draw": markets["draw"],
        "away_win": markets["away_win"],
        "btts_yes": markets["btts_yes"],
        "over_2_5": markets["over_2_5"],
        "most_likely_score": f'{top_score["home_goals"]}-{top_score["away_goals"]}',
        "score_probability": top_score["probability"],
        "score_probabilities": matrix,
        "model_version": "poisson-baseline-0.1",
    }


def chronological_backtest(
    matches: Iterable[Any], *, min_team_matches: int = 5
) -> dict[str, Any]:
    """Rolling-origin evaluation; every target sees only strictly earlier dates."""
    rows = list(matches)
    completed = [
        row for row in rows
        if _value(row, "home_goals") is not None and _value(row, "away_goals") is not None
    ]
    completed.sort(key=lambda row: (_value(row, "match_date"), _value(row, "competition")))
    brier_values: list[float] = []
    baseline_brier_values: list[float] = []
    log_losses: list[float] = []
    exact_hits = 0
    evaluated = 0

    for target in completed:
        history = completed_before(
            rows, _value(target, "competition"), _value(target, "match_date")
        )
        forecast = forecast_fixture(target, history, min_team_matches=min_team_matches)
        if forecast is None:
            continue

        actual_home = int(_value(target, "home_goals"))
        actual_away = int(_value(target, "away_goals"))
        actual = 0 if actual_home > actual_away else 1 if actual_home == actual_away else 2
        probabilities = [
            forecast["home_win"], forecast["draw"], forecast["away_win"]
        ]
        outcome = [1.0 if index == actual else 0.0 for index in range(3)]
        brier_values.append(sum((p - y) ** 2 for p, y in zip(probabilities, outcome)))
        log_losses.append(-log(max(probabilities[actual], 1e-15)))

        prior = history
        counts = [0.0, 0.0, 0.0]
        for match in prior:
            h, a = int(_value(match, "home_goals")), int(_value(match, "away_goals"))
            counts[0 if h > a else 1 if h == a else 2] += 1.0
        total = sum(counts) + 3.0
        baseline = [(count + 1.0) / total for count in counts]
        baseline_brier_values.append(
            sum((p - y) ** 2 for p, y in zip(baseline, outcome))
        )

        predicted = forecast["most_likely_score"]
        exact_hits += predicted == f"{actual_home}-{actual_away}"
        evaluated += 1

    return {
        "evaluated_matches": evaluated,
        "exact_score_hits": exact_hits,
        "exact_score_hit_rate": exact_hits / evaluated if evaluated else None,
        "multiclass_brier_score": sum(brier_values) / len(brier_values) if brier_values else None,
        "baseline_brier_score": sum(baseline_brier_values) / len(baseline_brier_values) if baseline_brier_values else None,
        "log_loss": sum(log_losses) / len(log_losses) if log_losses else None,
        "model_version": "poisson-baseline-0.1",
        "chronological": True,
    }
