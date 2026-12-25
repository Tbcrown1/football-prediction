"""Isolated decision rules for optional independent prediction boards.

No network, storage, scheduler, or publication side effects are performed here.
"""
from __future__ import annotations

import re
from math import isfinite
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo

_SCORE_RE = re.compile(r"^(0|[1-9][0-9]*)-(0|[1-9][0-9]*)$")


def _utc(value: str | datetime) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _normalise_name(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Fixture team and competition names are required.")
    return " ".join(value.casefold().split())


@dataclass(frozen=True)
class FixtureIdentity:
    competition: str
    match_date: str
    home_team: str
    away_team: str
    kickoff_utc: str | None = None

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any], *, require_kickoff: bool = False) -> "FixtureIdentity":
        from datetime import date
        date_value = value.get("match_date")
        if not isinstance(date_value, str):
            raise ValueError("Fixture match_date must be an ISO date.")
        date.fromisoformat(date_value)
        kickoff_value = value.get("kickoff_time")
        kickoff_utc = None
        if isinstance(kickoff_value, str) and ("T" in kickoff_value or kickoff_value.endswith("Z")):
            kickoff = _utc(kickoff_value)
            if kickoff.astimezone(ZoneInfo("Africa/Lagos")).date().isoformat() != date_value:
                raise ValueError("Fixture kickoff date does not match the Africa/Lagos match date.")
            kickoff_utc = kickoff.isoformat()
        elif require_kickoff:
            raise ValueError("Provider kickoff_time must include a timezone-aware date and time.")
        return cls(
            competition=_normalise_name(value.get("competition")),
            match_date=date_value,
            home_team=_normalise_name(value.get("home_team")),
            away_team=_normalise_name(value.get("away_team")),
            kickoff_utc=kickoff_utc,
        )


@dataclass(frozen=True)
class AgreementDecision:
    publishable: bool
    agreed_score: str | None
    fixture: FixtureIdentity
    provider_count: int
    reason: str


def evaluate_three_source_agreement(
    fixture: Mapping[str, Any],
    observations: Iterable[Mapping[str, Any]],
    *,
    approved_provider_ids: Iterable[str],
    now: str | datetime,
    max_age_hours: int = 24,
) -> AgreementDecision:
    """Require exactly three distinct approved, fresh, unanimous score observations."""
    identity = FixtureIdentity.from_mapping(fixture)
    approved = {str(item).strip() for item in approved_provider_ids if str(item).strip()}
    if len(approved) != 3:
        return AgreementDecision(False, None, identity, 0, "Exactly three approved providers are required.")
    if max_age_hours <= 0:
        raise ValueError("max_age_hours must be positive.")

    current = _utc(now)
    seen: set[str] = set()
    scores: list[str] = []
    provider_kickoffs: list[datetime] = []
    for observation in observations:
        provider = str(observation.get("provider_id") or "").strip()
        if provider not in approved:
            continue
        if provider in seen:
            return AgreementDecision(False, None, identity, len(seen), "Duplicate provider observation.")
        seen.add(provider)
        try:
            observed_fixture = FixtureIdentity.from_mapping(observation, require_kickoff=True)
            score = str(observation.get("predicted_score") or "")
            observed_at = _utc(observation["observed_at"])
            provider_updated_at = observation["provider_updated_at"]
            if not isinstance(provider_updated_at, str) or not provider_updated_at.strip():
                raise ValueError("Provider update timestamp is required.")
        except (KeyError, TypeError, ValueError):
            return AgreementDecision(False, None, identity, len(seen), "Invalid or incomplete provider observation.")
        if (observed_fixture.competition, observed_fixture.match_date, observed_fixture.home_team, observed_fixture.away_team) != (identity.competition, identity.match_date, identity.home_team, identity.away_team):
            return AgreementDecision(False, None, identity, len(seen), "Provider fixture identity does not match.")
        provider_kickoff = _utc(observed_fixture.kickoff_utc)
        if identity.kickoff_utc and abs((provider_kickoff - _utc(identity.kickoff_utc)).total_seconds()) > 900:
            return AgreementDecision(False, None, identity, len(seen), "Provider kickoff differs from the canonical fixture by more than 15 minutes.")
        if not _SCORE_RE.fullmatch(score):
            return AgreementDecision(False, None, identity, len(seen), "Invalid exact-score format.")
        age_hours = (current - observed_at).total_seconds() / 3600
        if age_hours < 0 or age_hours > max_age_hours:
            return AgreementDecision(False, None, identity, len(seen), "Provider observation is stale or from the future.")
        try:
            source_updated = _utc(provider_updated_at)
        except ValueError:
            from datetime import date
            try:
                source_date = date.fromisoformat(provider_updated_at)
            except ValueError:
                return AgreementDecision(False, None, identity, len(seen), "Provider update timestamp is invalid.")
            if source_date != current.date():
                return AgreementDecision(False, None, identity, len(seen), "Provider prediction data was not updated today.")
        else:
            source_age_hours = (current - source_updated).total_seconds() / 3600
            if source_age_hours < 0 or source_age_hours > max_age_hours:
                return AgreementDecision(False, None, identity, len(seen), "Provider prediction data is stale or future-dated.")
        provider_kickoffs.append(provider_kickoff)
        scores.append(score)

    if len(seen) != 3:
        return AgreementDecision(False, None, identity, len(seen), "All three approved providers must supply a valid prediction.")
    if (max(provider_kickoffs) - min(provider_kickoffs)).total_seconds() > 900:
        return AgreementDecision(False, None, identity, len(seen), "Providers disagree on kickoff time by more than 15 minutes.")
    if current >= min(provider_kickoffs):
        return AgreementDecision(False, None, identity, len(seen), "Fixture has already kicked off; pre-match publication is closed.")
    if len(set(scores)) != 1:
        return AgreementDecision(False, None, identity, len(seen), "Exact-score predictions do not unanimously agree.")
    return AgreementDecision(True, scores[0], identity, len(seen), "All three approved providers agree.")


HIGH_CONFIDENCE_MIN_INDIVIDUAL_PROBABILITY = 0.65


@dataclass(frozen=True)
class HighConfidencePolicy:
    min_calibration_samples: int = 300
    min_calibration_dates: int = 30
    min_prediction_probability: float = 0.70
    min_individual_probability: float = HIGH_CONFIDENCE_MIN_INDIVIDUAL_PROBABILITY
    max_expected_calibration_error: float = 0.05
    min_brier_skill_score: float = 0.01
    min_accuracy_lower_bound: float = 0.65
    min_model_agreement: int = 3


@dataclass(frozen=True)
class HighConfidenceDecision:
    publishable: bool
    market: str | None
    selection: str | None
    probability: float | None
    agreeing_models: tuple[str, ...]
    reason: str


def _probability_vector(values: Mapping[str, Any]) -> dict[str, float] | None:
    aliases = {"home": "home_win", "draw": "draw", "away": "away_win"}
    result = {}
    for short, long_name in aliases.items():
        raw = values.get(short, values.get(long_name))
        if not isinstance(raw, (int, float)):
            return None
        number = float(raw)
        if not isfinite(number) or not 0.0 <= number <= 1.0:
            return None
        result[short] = number
    if abs(sum(result.values()) - 1.0) > 0.01:
        return None
    return result


def _wilson_lower_bound(successes: int, sample_count: int, z: float = 1.96) -> float:
    if sample_count <= 0:
        return 0.0
    rate = successes / sample_count
    z2 = z * z
    denominator = 1.0 + z2 / sample_count
    centre = rate + z2 / (2.0 * sample_count)
    margin = z * ((rate * (1.0 - rate) / sample_count + z2 / (4.0 * sample_count * sample_count)) ** 0.5)
    return max(0.0, (centre - margin) / denominator)


def build_high_confidence_calibration(
    archive_records: Iterable[Mapping[str, Any]],
    actual_results: Mapping[str, Mapping[str, Any]],
    *,
    model_families: Iterable[str] = ("poisson", "dixon_coles", "elo", "ml_logistic"),
) -> dict[str, dict[str, dict[str, float | int]]]:
    """Build per-model, per-predicted-outcome evidence from trusted settled snapshots.

    Each sample is included only when that model's highest-probability 1X2
    outcome was the selected class. ECE, binary Brier skill and a 95% Wilson
    accuracy lower bound are computed on that exact selected-prediction sample.
    """
    model_families = tuple(str(name) for name in model_families)
    if not model_families or len(set(model_families)) != len(model_families):
        raise ValueError("model_families must contain unique model names.")
    # The archive stores one immutable forecast per fixture, model version and
    # forecast date. Repeated daily snapshots of the same fixture are not
    # independent calibration samples: keep only the newest pre-match snapshot.
    ordered_records = sorted(
        list(archive_records),
        key=lambda item: str(item.get("generated_at") or ""),
        reverse=True,
    )
    unique_records = []
    seen_match_ids: set[str] = set()
    for record in ordered_records:
        match_id = record.get("match_id")
        if not match_id:
            continue
        match_key = str(match_id)
        if match_key in seen_match_ids:
            continue
        seen_match_ids.add(match_key)
        unique_records.append(record)
    samples: dict[str, dict[str, list[tuple[float, int, str]]]] = {
        outcome: {model: [] for model in model_families}
        for outcome in ("home", "draw", "away")
    }
    for record in unique_records:
        match_id = record.get("match_id")
        actual_row = actual_results.get(str(match_id)) if match_id is not None else None
        forecast = record.get("forecast")
        if not isinstance(actual_row, Mapping) or not isinstance(forecast, Mapping):
            continue
        try:
            home_goals = actual_row["home_goals"]
            away_goals = actual_row["away_goals"]
            match_date = actual_row["match_date"]
            if type(home_goals) is not int or type(away_goals) is not int or min(home_goals, away_goals) < 0:
                continue
            if not isinstance(match_date, str) or date.fromisoformat(match_date).isoformat() != match_date:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        actual = "home" if home_goals > away_goals else "draw" if home_goals == away_goals else "away"
        for model_name in model_families:
            model = forecast.get(model_name)
            if not isinstance(model, Mapping):
                continue
            probabilities = _probability_vector(model)
            if probabilities is None:
                continue
            selected = max(probabilities, key=probabilities.get)
            if probabilities[selected] >= HIGH_CONFIDENCE_MIN_INDIVIDUAL_PROBABILITY:
                samples[selected][model_name].append((probabilities[selected], int(selected == actual), match_date))

    report: dict[str, dict[str, dict[str, float | int]]] = {}
    for outcome, model_samples in samples.items():
        report[outcome] = {}
        for model_name, pairs in model_samples.items():
            count = len(pairs)
            if not count:
                continue
            successes = sum(hit for _, hit, _ in pairs)
            base_rate = successes / count
            brier = sum((probability - hit) ** 2 for probability, hit, _ in pairs) / count
            distinct_dates = len({match_date for _, _, match_date in pairs})
            baseline_brier = base_rate * (1.0 - base_rate)
            calibration_error = 0.0
            for bin_index in range(10):
                lower, upper = bin_index / 10, (bin_index + 1) / 10
                bucket = [
                    (probability, hit) for probability, hit, _ in pairs
                    if lower <= probability < upper or (bin_index == 9 and probability == 1.0)
                ]
                if bucket:
                    predicted = sum(item[0] for item in bucket) / len(bucket)
                    observed = sum(item[1] for item in bucket) / len(bucket)
                    calibration_error += len(bucket) / count * abs(predicted - observed)
            report[outcome][model_name] = {
                "sample_count": count,
                "distinct_match_dates": distinct_dates,
                "expected_calibration_error": calibration_error,
                "brier_score": brier,
                "baseline_brier_score": baseline_brier,
                "accuracy_lower_bound": _wilson_lower_bound(successes, count),
                "probability_threshold": HIGH_CONFIDENCE_MIN_INDIVIDUAL_PROBABILITY,
            }
    return report


def extract_holdout_high_confidence_calibration(
    holdout_report: Mapping[str, Any],
) -> dict[str, dict[str, dict[str, float | int]]]:
    """Extract per-model top-pick calibration from the chronological holdout.

    This is a strictly out-of-sample report generated by the existing
    walk-forward evaluator. It is preferred over the shorter live archive;
    the decision gate still enforces minimum per-outcome samples and metrics.
    """
    if (
        holdout_report.get("chronological") is not True
        or holdout_report.get("same_day_results_excluded") is not True
        or int(holdout_report.get("holdout_matches", 0) or 0) < 300
        or int(holdout_report.get("holdout_unique_dates", 0) or 0) < 30
    ):
        return {}
    models = holdout_report.get("models")
    if not isinstance(models, Mapping):
        return {}
    result: dict[str, dict[str, dict[str, float | int]]] = {
        outcome: {} for outcome in ("home", "draw", "away")
    }
    outcome_keys = {"home": "home_win", "draw": "draw", "away": "away_win"}
    for model_name, model_report in models.items():
        if not isinstance(model_report, Mapping):
            continue
        by_outcome = model_report.get("top_selection_calibration")
        if not isinstance(by_outcome, Mapping):
            continue
        for outcome, evidence in by_outcome.items():
            if outcome not in outcome_keys or not isinstance(evidence, Mapping):
                continue
            try:
                normalized = {
                    "sample_count": int(evidence["sample_count"]),
                    "distinct_match_dates": int(holdout_report["holdout_unique_dates"]),
                    "expected_calibration_error": float(evidence["expected_calibration_error"]),
                    "brier_score": float(evidence["brier_score"]),
                    "baseline_brier_score": float(evidence["baseline_brier_score"]),
                    "accuracy_lower_bound": float(evidence["accuracy_lower_bound"]),
                    "probability_threshold": float(evidence["probability_threshold"]),
                }
            except (KeyError, TypeError, ValueError):
                continue
            if all(isfinite(float(value)) for key, value in normalized.items() if key != "sample_count"):
                result[outcome][str(model_name)] = normalized
    return result


def evaluate_high_confidence_candidate(
    model_probabilities: Mapping[str, Mapping[str, float]],
    calibration: Mapping[str, Mapping[str, Mapping[str, Any]]],
    *,
    policy: HighConfidencePolicy = HighConfidencePolicy(),
) -> HighConfidenceDecision:
    """Require consensus and separately passing calibration evidence for every agreeing model."""
    valid: dict[str, dict[str, float]] = {}
    for model, values in model_probabilities.items():
        if not isinstance(values, Mapping):
            continue
        probabilities = _probability_vector(values)
        if probabilities is not None:
            valid[str(model)] = probabilities

    if len(valid) < policy.min_model_agreement:
        return HighConfidenceDecision(False, None, None, None, (), "Insufficient valid independent model outputs.")
    picks = {model: max(values, key=values.get) for model, values in valid.items()}
    counts = {selection: sum(pick == selection for pick in picks.values()) for selection in ("home", "draw", "away")}
    selection = max(counts, key=counts.get)
    agreeing = tuple(sorted(model for model, pick in picks.items() if pick == selection))
    if len(agreeing) < policy.min_model_agreement:
        return HighConfidenceDecision(False, None, None, None, agreeing, "Models do not reach the required outcome consensus.")

    probability = sum(valid[model][selection] for model in agreeing) / len(agreeing)
    if any(valid[model][selection] < policy.min_individual_probability for model in agreeing):
        return HighConfidenceDecision(False, "1X2", selection, probability, agreeing, "At least one agreeing model is below the individual probability threshold.")

    evidence_by_model = calibration.get(selection, {})
    for model in agreeing:
        evidence = evidence_by_model.get(model, {}) if isinstance(evidence_by_model, Mapping) else {}
        try:
            sample_count = int(evidence["sample_count"])
            distinct_dates = int(evidence["distinct_match_dates"])
            ece = float(evidence["expected_calibration_error"])
            brier = float(evidence["brier_score"])
            baseline_brier = float(evidence["baseline_brier_score"])
            lower_bound = float(evidence["accuracy_lower_bound"])
        except (KeyError, TypeError, ValueError):
            return HighConfidenceDecision(False, "1X2", selection, probability, agreeing, f"Calibration evidence is missing for {model}.")

        if not all(isfinite(value) for value in (ece, brier, baseline_brier, lower_bound)):
            reason = f"Calibration evidence for {model} contains a non-finite value."
        elif float(evidence.get("probability_threshold", 0.0)) < policy.min_individual_probability:
            reason = f"{model} calibration evidence does not cover the high-confidence probability range."
        elif sample_count < policy.min_calibration_samples or distinct_dates < policy.min_calibration_dates:
            reason = f"{model} has insufficient settled calibration samples or distinct match dates."
        elif not 0 <= ece <= policy.max_expected_calibration_error:
            reason = f"{model} calibration error exceeds the approved limit."
        elif baseline_brier <= 0 or brier < 0 or brier >= baseline_brier or (baseline_brier - brier) / baseline_brier < policy.min_brier_skill_score:
            reason = f"{model} Brier score does not sufficiently outperform its matched baseline."
        elif not policy.min_accuracy_lower_bound <= lower_bound <= 1:
            reason = f"{model} accuracy confidence bound does not meet the approved limit."
        else:
            continue
        return HighConfidenceDecision(False, "1X2", selection, probability, agreeing, reason)

    if probability < policy.min_prediction_probability:
        return HighConfidenceDecision(False, "1X2", selection, probability, agreeing, "Consensus probability is below the approved threshold.")
    return HighConfidenceDecision(True, "1X2", selection, probability, agreeing, "Model consensus and per-model out-of-sample calibration gates passed.")
