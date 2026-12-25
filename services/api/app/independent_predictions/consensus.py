"""Strict three-provider exact-score agreement rules.

This module is deliberately provider-agnostic. Network adapters and persistence are
implemented separately; this module only decides whether supplied evidence qualifies.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
import unicodedata
from typing import Iterable


@dataclass(frozen=True)
class SourcePrediction:
    provider: str
    competition: str
    match_date: str
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    kickoff_at: str
    captured_at: str
    source_fixture_id: str | None = None


def _aware_datetime(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an ISO-8601 datetime.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset.")
    return parsed.astimezone(timezone.utc)


def _identity_text(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Fixture identity fields must be non-empty strings.")
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    result = " ".join(re.findall(r"[a-z0-9]+", normalized.casefold()))
    if not result:
        raise ValueError("Fixture identity fields must contain letters or digits.")
    return result


def canonical_fixture_key(prediction: SourcePrediction) -> tuple[str, str, str, str]:
    """Strict identity; uncertain aliases are rejected rather than guessed."""
    try:
        match_date = datetime.strptime(prediction.match_date, "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError("match_date must use YYYY-MM-DD.") from exc
    if match_date != prediction.match_date:
        raise ValueError("match_date must use YYYY-MM-DD.")
    return (
        _identity_text(prediction.competition),
        match_date,
        _identity_text(prediction.home_team),
        _identity_text(prediction.away_team),
    )


def evaluate_three_source_agreement(
    predictions: Iterable[SourcePrediction],
    required_providers: tuple[str, str, str],
    *,
    now: datetime | None = None,
    freshness_hours: int = 36,
) -> dict:
    """Return a publication decision; partial or stale evidence never qualifies."""
    rows = list(predictions)
    if (
        len(required_providers) != 3
        or any(not isinstance(provider, str) or not provider.strip() for provider in required_providers)
        or len({provider.strip().casefold() for provider in required_providers}) != 3
    ):
        raise ValueError("Exactly three non-empty, distinct required providers must be configured.")
    if freshness_hours <= 0:
        raise ValueError("freshness_hours must be positive.")
    required = {provider.strip().casefold() for provider in required_providers}
    if any(not isinstance(row, SourcePrediction) or not isinstance(row.provider, str) or not row.provider.strip() for row in rows):
        return {"publish": False, "reason": "invalid_provider_prediction", "agreed_score": None}
    found = [row.provider.strip().casefold() for row in rows]
    if len(rows) != 3 or set(found) != required or len(set(found)) != 3:
        return {"publish": False, "reason": "missing_or_duplicate_provider", "agreed_score": None}

    reference_key = None
    scorelines: set[tuple[int, int]] = set()
    kickoff_times: list[datetime] = []
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")
    current = current.astimezone(timezone.utc)
    for row in rows:
        if any(type(score) is not int or score < 0 for score in (row.home_goals, row.away_goals)):
            return {"publish": False, "reason": "invalid_score", "agreed_score": None}
        try:
            key = canonical_fixture_key(row)
            kickoff = _aware_datetime(row.kickoff_at, "kickoff_at")
            captured = _aware_datetime(row.captured_at, "captured_at")
        except ValueError:
            return {"publish": False, "reason": "invalid_fixture_or_timestamp", "agreed_score": None}
        if reference_key is None:
            reference_key = key
        elif key != reference_key:
            return {"publish": False, "reason": "fixture_identity_mismatch", "agreed_score": None}
        kickoff_times.append(kickoff)
        if kickoff <= current:
            return {"publish": False, "reason": "match_not_upcoming", "agreed_score": None}
        if captured > current + timedelta(minutes=5):
            return {"publish": False, "reason": "provider_timestamp_in_future", "agreed_score": None}
        if current - captured > timedelta(hours=freshness_hours):
            return {"publish": False, "reason": "stale_provider_prediction", "agreed_score": None}
        scorelines.add((row.home_goals, row.away_goals))

    if (max(kickoff_times) - min(kickoff_times)) > timedelta(minutes=15):
        return {"publish": False, "reason": "kickoff_time_mismatch", "agreed_score": None}
    if len(scorelines) != 1:
        return {"publish": False, "reason": "scoreline_disagreement", "agreed_score": None}
    home, away = next(iter(scorelines))
    return {
        "publish": True,
        "reason": "three_source_exact_score_agreement",
        "agreed_score": f"{home}-{away}",
    }
