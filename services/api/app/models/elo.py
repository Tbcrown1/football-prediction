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

    # Apply all results from a calendar date against the same opening ratings.
    # Date-only sources do not establish an ordering between same-day fixtures.
    index = 0
    while index < len(matches):
        match_date = _get(matches[index], "match_date")
        end = index
        while end < len(matches) and _get(matches[end], "match_date") == match_date:
            end += 1

        opening_ratings = dict(ratings)
        rating_deltas: dict[str, float] = {}
        for match in matches[index:end]:
            home, away = _get(match, "home_team"), _get(match, "away_team")
            if not home or not away:
                continue
            home_rating = opening_ratings.get(home, initial_rating)
            away_rating = opening_ratings.get(away, initial_rating)
            home_goals = int(_get(match, "home_goals"))
            away_goals = int(_get(match, "away_goals"))
            actual_home = (
                1.0 if home_goals > away_goals
                else 0.5 if home_goals == away_goals
                else 0.0
            )
            expected_home = expected_score(
                home_rating, away_rating, home_advantage
            )
            expected_away = expected_score(
                away_rating, home_rating, -home_advantage
            )
            rating_deltas[home] = rating_deltas.get(home, 0.0) + (
                k_factor * (actual_home - expected_home)
            )
            rating_deltas[away] = rating_deltas.get(away, 0.0) + (
                k_factor * ((1.0 - actual_home) - expected_away)
            )
            score_pairs.append((home_goals, away_goals))

        for team, delta in rating_deltas.items():
            ratings[team] = opening_ratings.get(team, initial_rating) + delta
        index = end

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
