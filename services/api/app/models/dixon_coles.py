"""Low-score Dixon–Coles adjustment factor."""
from __future__ import annotations

def correction(home_goals: int, away_goals: int, home_rate: float, away_rate: float, rho: float) -> float:
    if home_rate <= 0 or away_rate <= 0:
        raise ValueError("goal rates must be positive for Dixon-Coles correction")
    if (home_goals, away_goals) == (0, 0):
        return 1 - home_rate * away_rate * rho
    if (home_goals, away_goals) == (0, 1):
        return 1 + home_rate * rho
    if (home_goals, away_goals) == (1, 0):
        return 1 + away_rate * rho
    if (home_goals, away_goals) == (1, 1):
        return 1 - rho
    return 1.0

def apply_correction(matrix: list[dict], home_rate: float, away_rate: float, rho: float) -> list[dict]:
    adjusted = []
    for row in matrix:
        factor = correction(row["home_goals"], row["away_goals"], home_rate, away_rate, rho)
        probability = row["probability"] * factor
        if probability < 0:
            raise ValueError("parameters produced a negative score probability")
        adjusted.append({**row, "probability": probability})
    total = sum(row["probability"] for row in adjusted)
    if total <= 0:
        raise ValueError("adjusted probability mass must be positive")
    return [{**row, "probability": row["probability"] / total} for row in adjusted]
