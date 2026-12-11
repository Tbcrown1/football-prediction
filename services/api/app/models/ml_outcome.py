"""Pure-Python multinomial logistic model for 1X2 probabilities.

This is a transparent, dependency-light machine-learning candidate. Features are
computed from completed matches strictly before each fixture date. It is not
promoted automatically; chronological evaluation and governance gates apply.
"""
from __future__ import annotations

from math import exp
from typing import Any, Iterable

from app.models.elo import ratings_before


def _get(row: Any, key: str):
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        return getattr(row, key, None)


def _prior_matches(history: Iterable[Any], competition: str, before_date: str) -> list[Any]:
    return [
        row for row in history
        if _get(row, "competition") == competition
        and _get(row, "match_date") < before_date
        and _get(row, "home_goals") is not None
        and _get(row, "away_goals") is not None
    ]


def _team_form(matches: list[Any], team: str) -> tuple[float, float, float, int]:
    appearances = []
    for match in matches:
        if _get(match, "home_team") == team:
            gf, ga = int(_get(match, "home_goals")), int(_get(match, "away_goals"))
        elif _get(match, "away_team") == team:
            gf, ga = int(_get(match, "away_goals")), int(_get(match, "home_goals"))
        else:
            continue
        points = 3.0 if gf > ga else 1.0 if gf == ga else 0.0
        appearances.append((_get(match, "match_date"), gf, ga, points))
    appearances.sort(key=lambda item: item[0])
    recent = appearances[-5:]
    if not recent:
        return 0.0, 0.0, 0.0, 0
    n = len(recent)
    return (
        sum(item[3] for item in recent) / n / 3.0,
        sum(item[1] for item in recent) / n / 3.0,
        sum(item[2] for item in recent) / n / 3.0,
        len(appearances),
    )


def feature_vector(
    fixture: Any, history: Iterable[Any], *, minimum_history: int = 12
) -> list[float] | None:
    competition = _get(fixture, "competition")
    match_date = _get(fixture, "match_date")
    home, away = _get(fixture, "home_team"), _get(fixture, "away_team")
    if not all((competition, match_date, home, away)):
        return None

    prior = _prior_matches(history, competition, match_date)
    if len(prior) < minimum_history:
        return None
    home_form, home_gf, home_ga, home_n = _team_form(prior, home)
    away_form, away_gf, away_ga, away_n = _team_form(prior, away)
    if home_n == 0 or away_n == 0:
        return None

    league_home = sum(int(_get(m, "home_goals")) for m in prior) / len(prior)
    league_away = sum(int(_get(m, "away_goals")) for m in prior) / len(prior)
    ratings, _ = ratings_before(prior, competition, match_date)
    elo_difference = (
        ratings.get(home, 1500.0) - ratings.get(away, 1500.0)
    ) / 400.0

    # Inputs are scaled to comparable ranges; first term is the intercept.
    return [
        1.0,
        home_form,
        away_form,
        home_gf,
        home_ga,
        away_gf,
        away_ga,
        elo_difference,
        league_home / 3.0,
        league_away / 3.0,
        min(home_n, 10) / 10.0,
        min(away_n, 10) / 10.0,
    ]


def build_training_examples(
    matches: Iterable[Any], competition: str, *, minimum_history: int = 12
) -> tuple[list[list[float]], list[int]]:
    rows = [
        row for row in matches
        if _get(row, "competition") == competition
        and _get(row, "home_goals") is not None
        and _get(row, "away_goals") is not None
    ]
    rows.sort(key=lambda row: (
        _get(row, "match_date"), _get(row, "home_team"), _get(row, "away_team")
    ))
    history: list[Any] = []
    features: list[list[float]] = []
    labels: list[int] = []
    index = 0

    while index < len(rows):
        match_date = _get(rows[index], "match_date")
        end = index
        while end < len(rows) and _get(rows[end], "match_date") == match_date:
            end += 1
        # Build every training example for this date from the same pre-date history.
        for target in rows[index:end]:
            vector = feature_vector(
                target, history, minimum_history=minimum_history
            )
            if vector is None:
                continue
            home_goals = int(_get(target, "home_goals"))
            away_goals = int(_get(target, "away_goals"))
            label = 0 if home_goals > away_goals else 1 if home_goals == away_goals else 2
            features.append(vector)
            labels.append(label)
        history.extend(rows[index:end])
        index = end

    return features, labels


def _softmax(logits: list[float]) -> list[float]:
    maximum = max(logits)
    values = [exp(max(-60.0, value - maximum)) for value in logits]
    total = sum(values)
    return [value / total for value in values]


def fit_model(
    history: Iterable[Any], competition: str, *,
    minimum_examples: int = 40, epochs: int = 500,
    learning_rate: float = 0.15, l2: float = 0.01,
) -> dict[str, Any] | None:
    features, labels = build_training_examples(history, competition)
    if len(features) < minimum_examples or len(set(labels)) < 3:
        return None

    width = len(features[0])
    weights = [[0.0] * width for _ in range(3)]
    sample_count = len(features)

    for _ in range(epochs):
        gradients = [[0.0] * width for _ in range(3)]
        for vector, label in zip(features, labels):
            probabilities = _softmax([
                sum(weight * value for weight, value in zip(class_weights, vector))
                for class_weights in weights
            ])
            for class_index in range(3):
                error = probabilities[class_index] - (1.0 if label == class_index else 0.0)
                for feature_index, value in enumerate(vector):
                    gradients[class_index][feature_index] += error * value
        for class_index in range(3):
            for feature_index in range(width):
                penalty = 0.0 if feature_index == 0 else l2 * weights[class_index][feature_index]
                gradient = gradients[class_index][feature_index] / sample_count + penalty
                weights[class_index][feature_index] -= learning_rate * gradient

    return {
        "weights": weights,
        "feature_count": width,
        "training_examples": sample_count,
        "classes": ["home_win", "draw", "away_win"],
        "model_version": "multinomial-logistic-0.1",
    }


def predict_probabilities(
    fixture: Any, history: Iterable[Any], model: dict[str, Any] | None
) -> dict[str, float] | None:
    if model is None:
        return None
    vector = feature_vector(fixture, history)
    if vector is None or len(vector) != model["feature_count"]:
        return None
    probabilities = _softmax([
        sum(weight * value for weight, value in zip(class_weights, vector))
        for class_weights in model["weights"]
    ])
    return {
        "home_win": probabilities[0],
        "draw": probabilities[1],
        "away_win": probabilities[2],
    }
