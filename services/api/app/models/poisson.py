"""Independent Poisson scoreline model primitives.

Inputs are expected goal rates estimated from historical football data.
This module does not fetch or consume third-party predictions.
"""
from __future__ import annotations
from math import exp, factorial
from typing import Any

def poisson_probability(goals: int, rate: float) -> float:
    if goals < 0 or rate < 0:
        raise ValueError("goals and rate must be non-negative")
    if rate == 0:
        return 1.0 if goals == 0 else 0.0
    return exp(-rate) * rate ** goals / factorial(goals)

def score_matrix(home_rate: float, away_rate: float, max_goals: int = 8) -> list[dict[str, Any]]:
    if home_rate < 0 or away_rate < 0:
        raise ValueError("goal rates must be non-negative")
    if not 1 <= max_goals <= 15:
        raise ValueError("max_goals must be between 1 and 15")
    matrix = []
    for home_goals in range(max_goals + 1):
        for away_goals in range(max_goals + 1):
            probability = poisson_probability(home_goals, home_rate) * poisson_probability(away_goals, away_rate)
            matrix.append({"home_goals": home_goals, "away_goals": away_goals, "probability": probability})
    # Normalize the finite score grid so downstream market probabilities sum to one.
    total = sum(row["probability"] for row in matrix)
    return [{**row, "probability": row["probability"] / total} for row in matrix]

def summarize_market_probabilities(matrix: list[dict[str, Any]]) -> dict[str, float]:
    home = draw = away = btts = over_25 = 0.0
    for row in matrix:
        h, a, p = row["home_goals"], row["away_goals"], row["probability"]
        if h > a: home += p
        elif h == a: draw += p
        else: away += p
        if h > 0 and a > 0: btts += p
        if h + a >= 3: over_25 += p
    return {"home_win": home, "draw": draw, "away_win": away, "btts_yes": btts, "over_2_5": over_25}

def most_likely_score(matrix: list[dict[str, Any]]) -> dict[str, Any]:
    if not matrix:
        raise ValueError("score matrix cannot be empty")
    return max(matrix, key=lambda row: row["probability"])
