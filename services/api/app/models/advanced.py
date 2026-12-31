"""Additional candidate models. They earn publication only through the same gates.

* Time-weighted Dixon-Coles: team attack and defence fitted by league, with
  recent matches weighted more, shrinkage for thin samples and a fitted rho.
* Margin Elo: goal-difference scaled updates, partial reset between seasons and
  a draw probability that depends on how close the teams are.
"""
from __future__ import annotations

from datetime import date
from math import exp, log
from typing import Any

from app.models.dixon_coles import apply_correction, correction
from app.models.poisson import score_matrix

HALF_LIFE_DAYS = 365.0
PRIOR_GOALS = 4.0  # pseudo-observations pulling each rating to league average
MIN_TEAM_MATCHES = 5


def fit_decay_dixon_coles(
    history: list[Any], competition: str, *, as_of: str, iterations: int = 25
) -> dict[str, Any] | None:
    matches = [
        m for m in history
        if m["competition"] == competition and m["match_date"] < as_of
        and m["home_goals"] is not None and m["away_goals"] is not None
    ]
    if len(matches) < 60:
        return None
    end = date.fromisoformat(as_of)
    data = [
        (
            m["home_team"], m["away_team"], int(m["home_goals"]), int(m["away_goals"]),
            0.5 ** ((end - date.fromisoformat(m["match_date"])).days / HALF_LIFE_DAYS),
        )
        for m in matches
    ]
    teams = {t for h, a, *_ in data for t in (h, a)}
    counts = dict.fromkeys(teams, 0)
    scored = dict.fromkeys(teams, PRIOR_GOALS)
    conceded = dict.fromkeys(teams, PRIOR_GOALS)
    for h, a, hg, ag, w in data:
        counts[h] += 1
        counts[a] += 1
        scored[h] += w * hg
        scored[a] += w * ag
        conceded[h] += w * ag
        conceded[a] += w * hg
    total_weight = sum(row[4] for row in data)
    home_goals = sum(w * hg for _, _, hg, _, w in data) / total_weight
    away_goals = sum(w * ag for _, _, _, ag, w in data) / total_weight
    if home_goals <= 0 or away_goals <= 0:
        return None

    attack = dict.fromkeys(teams, 1.0)
    defence = dict.fromkeys(teams, 1.0)  # multiplier on goals conceded
    for _ in range(iterations):
        expected = dict.fromkeys(teams, PRIOR_GOALS)
        for h, a, _, _, w in data:
            expected[h] += w * home_goals * defence[a]
            expected[a] += w * away_goals * defence[h]
        attack = {t: scored[t] / expected[t] for t in teams}
        expected = dict.fromkeys(teams, PRIOR_GOALS)
        for h, a, _, _, w in data:
            expected[h] += w * away_goals * attack[a]
            expected[a] += w * home_goals * attack[h]
        defence = {t: conceded[t] / expected[t] for t in teams}

    low_scores = [
        (hg, ag, home_goals * attack[h] * defence[a], away_goals * attack[a] * defence[h], w)
        for h, a, hg, ag, w in data if hg <= 1 and ag <= 1
    ]

    def likelihood(rho: float) -> float:
        total = 0.0
        for hg, ag, lam, mu, w in low_scores:
            factor = correction(hg, ag, lam, mu, rho)
            if factor <= 0:
                return float("-inf")
            total += w * log(factor)
        return total

    rho = max((step / 100 for step in range(-18, 11)), key=likelihood)
    return {
        "attack": attack, "defence": defence, "counts": counts,
        "home_goals": home_goals, "away_goals": away_goals, "rho": rho,
    }


def decay_matrix(fixture: Any, model: dict[str, Any] | None):
    """Return (home_rate, away_rate, score matrix) or None."""
    if model is None:
        return None
    home, away = fixture["home_team"], fixture["away_team"]
    if min(model["counts"].get(home, 0), model["counts"].get(away, 0)) < MIN_TEAM_MATCHES:
        return None
    lam = min(6.0, max(0.05, model["home_goals"] * model["attack"][home] * model["defence"][away]))
    mu = min(6.0, max(0.05, model["away_goals"] * model["attack"][away] * model["defence"][home]))
    matrix = score_matrix(lam, mu, max_goals=8)
    try:
        matrix = apply_correction(matrix, lam, mu, model["rho"])
    except ValueError:
        pass
    return lam, mu, matrix


def margin_elo(fixture: Any, history: list[Any], *, home_advantage: float = 65.0):
    competition, match_date = fixture["competition"], fixture["match_date"]
    matches = sorted(
        (
            m for m in history
            if m["competition"] == competition and m["match_date"] < match_date
            and m["home_goals"] is not None and m["away_goals"] is not None
        ),
        key=lambda m: m["match_date"],
    )
    if len(matches) < 40:
        return None
    ratings: dict[str, float] = {}
    season = None
    draws = 0

    def season_of(row):
        year, month = int(row["match_date"][:4]), int(row["match_date"][5:7])
        return year if month >= 7 else year - 1

    def regress():
        for team in ratings:
            ratings[team] += (1500.0 - ratings[team]) * 0.25

    index = 0
    while index < len(matches):
        day = matches[index]["match_date"]
        if season is not None and season_of(matches[index]) != season:
            regress()
        season = season_of(matches[index])
        deltas: dict[str, float] = {}
        while index < len(matches) and matches[index]["match_date"] == day:
            m = matches[index]
            index += 1
            home, away = m["home_team"], m["away_team"]
            diff = ratings.get(home, 1500.0) - ratings.get(away, 1500.0) + home_advantage
            expected = 1.0 / (1.0 + 10 ** (-diff / 400.0))
            margin = int(m["home_goals"]) - int(m["away_goals"])
            draws += margin == 0
            actual = 1.0 if margin > 0 else 0.0 if margin < 0 else 0.5
            change = 18.0 * (1.0 + log(max(abs(margin), 1))) * (actual - expected)
            deltas[home] = deltas.get(home, 0.0) + change
            deltas[away] = deltas.get(away, 0.0) - change
        for team, change in deltas.items():
            ratings[team] = ratings.get(team, 1500.0) + change
    if season_of(fixture) != season:
        regress()

    home_rating = ratings.get(fixture["home_team"], 1500.0)
    away_rating = ratings.get(fixture["away_team"], 1500.0)
    diff = home_rating - away_rating + home_advantage
    expected = 1.0 / (1.0 + 10 ** (-diff / 400.0))
    base_draw = draws / len(matches)
    draw = min(0.36, max(0.08, base_draw * 1.12 * exp(-((diff / 400.0) ** 2))))
    draw = min(draw, 1.8 * min(expected, 1.0 - expected))
    return {
        "home_win": expected - draw / 2,
        "draw": draw,
        "away_win": 1.0 - expected - draw / 2,
        "home_rating": home_rating,
        "away_rating": away_rating,
    }
