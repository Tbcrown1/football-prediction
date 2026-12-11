"""Chronological Elo ratings and 1X2 probabilities.

Ratings are reconstructed from completed matches strictly before the target date.
Matches on the target date are excluded because date-only source data does not
provide a trustworthy ordering relative to kickoff.
"""
from __future__ import annotations

from typing import Any, Iterable


def expected_score(
    rating: float, opponent_rating: float, home_advantage: float = 0.0
) -> float:
    return 1.0 / (1.0 + 10.0 ** ((opponent_rating - rating - home_advantage) / 400.0))


def update_rating(
    rating: float, opponent_rating: float, actual_score: float,
    k_factor: float = 20.0, home_advantage: float = 0.0,
) -> float:
    if not 0.0 <= actual_score <= 1.0:
        raise ValueError("actual_score must be between 0 and 1")
    if k_factor <= 0:
        raise ValueError("k_factor must be positive")
    return rating + k_factor * (
        actual_score - expected_score(rating, opponent_rating, home_advantage)
    )


def _get(row: Any, key: str):
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        return getattr(row, key, None)


def ratings_before(
    history: Iterable[Any], competition: str, before_date: str,
    *, initial_rating: float = 1500.0, k_factor: float = 20.0,
    home_advantage: float = 60.0,
) -> tuple[dict[str, float], list[tuple[int, int]]]:
    """Replay prior results in deterministic order and return ratings + scores."""
    matches = [
        row for row in history
        if _get(row, "competition") == competition
        and _get(row, "match_date") < before_date
        and _get(row, "home_goals") is not None
        and _get(row, "away_goals") is not None
    ]
    matches.sort(key=lambda row: (
        _get(row, "match_date"), _get(row, "home_team"), _get(row, "away_team")
    ))
    ratings: dict[str, float] = {}
    score_pairs: list[tuple[int, int]] = []

    for match in matches:
        home, away = _get(match, "home_team"), _get(match, "away_team")
        if not home or not away:
            continue
        home_rating = ratings.get(home, initial_rating)
        away_rating = ratings.get(away, initial_rating)
        home_goals, away_goals = int(_get(match, "home_goals")), int(_get(match, "away_goals"))
        actual = 1.0 if home_goals > away_goals else 0.5 if home_goals == away_goals else 0.0
        ratings[home] = update_rating(
            home_rating, away_rating, actual, k_factor, home_advantage
        )
        ratings[away] = update_rating(
            away_rating, home_rating, 1.0 - actual, k_factor, -home_advantage
        )
        score_pairs.append((home_goals, away_goals))

    return ratings, score_pairs


def outcome_probabilities(
    fixture: Any, history: Iterable[Any], *, home_advantage: float = 60.0,
    draw_prior: float = 0.25, draw_prior_matches: float = 20.0,
) -> dict[str, float] | None:
    """Return Elo-derived 1X2 probabilities with a smoothed league draw rate."""
    competition = _get(fixture, "competition")
    match_date = _get(fixture, "match_date")
    home, away = _get(fixture, "home_team"), _get(fixture, "away_team")
    if not all((competition, match_date, home, away)):
        return None

    ratings, prior_scores = ratings_before(history, competition, match_date)
    if len(prior_scores) < 4:
        return None

    home_rating = ratings.get(home, 1500.0)
    away_rating = ratings.get(away, 1500.0)
    home_expected = expected_score(home_rating, away_rating, home_advantage)

    observed_draws = sum(1 for h, a in prior_scores if h == a)
    draw_rate = (observed_draws + draw_prior * draw_prior_matches) / (
        len(prior_scores) + draw_prior_matches
    )
    draw_rate = min(0.40, max(0.12, draw_rate))
    home_win = (1.0 - draw_rate) * home_expected
    away_win = (1.0 - draw_rate) * (1.0 - home_expected)
    return {
        "home_win": home_win,
        "draw": draw_rate,
        "away_win": away_win,
        "home_rating": home_rating,
        "away_rating": away_rating,
    }
