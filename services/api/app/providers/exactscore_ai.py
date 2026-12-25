"""ExactScore AI's documented, free, read-only prediction API adapter.

Provider terms explicitly allow reuse in apps, bots and articles with attribution.
This adapter only reads the provider's official JSON API; it does not scrape HTML.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from typing import Any, Callable
from zoneinfo import ZoneInfo

BASE_URL = "https://exactscoreai.com"
PROVIDER_ID = "exactscore_ai"
ATTRIBUTION_URL = "https://exactscoreai.com"
MAX_PAGES = 20
PAGE_SIZE = 100


class ProviderUnavailable(RuntimeError):
    """The provider could not supply a complete, valid API response."""


def _parse_kickoff(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Provider kickoff is missing.")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Provider kickoff must include a timezone.")
    return parsed


def _fetch_json(url: str, *, timeout: int, opener: Callable[..., Any]) -> dict[str, Any]:
    request = Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "FootballPredictionSite/1.0 (+https://football-prediction-2026.web.app)",
    })
    try:
        with opener(request, timeout=timeout) as response:
            if response.status != 200:
                raise ProviderUnavailable(f"ExactScore AI returned HTTP {response.status}.")
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderUnavailable("ExactScore AI API request failed.") from exc
    if not isinstance(payload, dict):
        raise ProviderUnavailable("ExactScore AI returned an invalid response object.")
    return payload


def fetch_predictions_for_date(
    match_date: str,
    *,
    now: datetime | None = None,
    timeout: int = 15,
    opener: Callable[..., Any] = urlopen,
    timezone_name: str = "Africa/Lagos",
) -> list[dict[str, Any]]:
    """Fetch every pending exact-score call for one date, with bounded pagination.

    A partial page sequence is an error rather than a misleading empty result.
    BTTS-only calls are deliberately excluded because they are not exact scores.
    """
    target_date = date.fromisoformat(match_date)
    local_zone = ZoneInfo(timezone_name)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    current = current.astimezone(timezone.utc)
    observed_at = current.isoformat()
    offset = 0
    total: int | None = None
    output: list[dict[str, Any]] = []

    for _ in range(MAX_PAGES):
        query = urlencode({"status": "pending", "limit": PAGE_SIZE, "offset": offset})
        payload = _fetch_json(f"{BASE_URL}/api/v1/predictions?{query}", timeout=timeout, opener=opener)
        items = payload.get("items")
        if not isinstance(items, list):
            raise ProviderUnavailable("ExactScore AI response is missing the predictions list.")
        try:
            reported_total = int(payload["total"])
            reported_limit = int(payload["limit"])
            reported_offset = int(payload["offset"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderUnavailable("ExactScore AI pagination metadata is invalid.") from exc
        if reported_limit != PAGE_SIZE or reported_offset != offset or reported_total < 0 or len(items) > PAGE_SIZE:
            raise ProviderUnavailable("ExactScore AI pagination metadata is inconsistent.")
        total = reported_total

        for item in items:
            if not isinstance(item, dict) or item.get("status") != "pending" or item.get("market") != "score":
                continue
            prediction = item.get("prediction")
            if not isinstance(prediction, dict):
                continue
            home_goals, away_goals = prediction.get("home"), prediction.get("away")
            if type(home_goals) is not int or type(away_goals) is not int or home_goals < 0 or away_goals < 0:
                continue
            try:
                kickoff = _parse_kickoff(item.get("kickoff"))
            except ValueError:
                continue
            if kickoff.astimezone(local_zone).date() != target_date or kickoff <= current:
                continue
            competition = item.get("competition")
            home = item.get("home")
            away = item.get("away")
            prediction_id = item.get("id")
            if not all(isinstance(value, str) and value.strip() for value in (competition, home, away, prediction_id, item.get("updatedAt"))):
                continue
            output.append({
                "provider_id": PROVIDER_ID,
                "provider_prediction_id": prediction_id,
                "provider_fixture_id": None,
                "competition": competition,
                "match_date": match_date,
                "kickoff_time": kickoff.isoformat(),
                "home_team": home,
                "away_team": away,
                "predicted_score": f"{home_goals}-{away_goals}",
                "observed_at": observed_at,
                "provider_updated_at": item.get("updatedAt"),
                "source_url": item.get("url") or f"{BASE_URL}/api/v1/predictions/{prediction_id}",
                "attribution_url": ATTRIBUTION_URL,
            })

        if offset + len(items) >= total:
            return output
        if not items:
            raise ProviderUnavailable("ExactScore AI returned an incomplete pagination page.")
        offset += len(items)

    if total is not None and offset < total:
        raise ProviderUnavailable("ExactScore AI pagination limit reached before all predictions were read.")
    return output
