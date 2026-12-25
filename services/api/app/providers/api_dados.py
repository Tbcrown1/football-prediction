"""Official API Dados Futebol exact-score prediction adapter."""
from __future__ import annotations

from datetime import date, datetime, timezone
from math import isfinite
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from typing import Any, Callable
from zoneinfo import ZoneInfo
import json
import re

BASE_URL = "https://futapi.p.rapidapi.com"
PROVIDER_ID = "api_dados"
RAPIDAPI_HOST = "futapi.p.rapidapi.com"
PAGE_SIZE = 100
MAX_PAGES = 20
MAX_PREDICTIONS_PER_DATE = 60
_SCORE_RE = re.compile(r"^(0|[1-9][0-9]*)-(0|[1-9][0-9]*)$")


class ProviderUnavailable(RuntimeError):
    """The provider could not supply a complete, valid response."""


class PredictionNotReady(RuntimeError):
    """The fixture exists, but the provider has not computed its prediction yet."""


def _get_json(url: str, *, api_key: str, timeout: int, opener: Callable[..., Any]) -> dict[str, Any]:
    request = Request(url, headers={
        "Accept": "application/json",
        "x-rapidapi-key": api_key,
        "x-rapidapi-host": RAPIDAPI_HOST,
    })
    try:
        with opener(request, timeout=timeout) as response:
            if response.status != 200:
                raise ProviderUnavailable(f"API Dados returned HTTP {response.status}.")
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 404:
            raise PredictionNotReady("API Dados has not calculated this fixture prediction yet.") from exc
        raise ProviderUnavailable(f"API Dados request failed with HTTP {exc.code}.") from exc
    except (URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderUnavailable("API Dados request failed.") from exc
    if not isinstance(payload, dict) or "data" not in payload:
        raise ProviderUnavailable("API Dados returned an invalid response envelope.")
    return payload


def fetch_predictions_for_date(
    match_date: str,
    *,
    api_key: str,
    now: datetime | None = None,
    timezone_name: str = "Africa/Lagos",
    timeout: int = 15,
    opener: Callable[..., Any] = urlopen,
) -> list[dict[str, Any]]:
    """Fetch exact-score predictions for scheduled fixtures on the selected local date."""
    target_date = date.fromisoformat(match_date)
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("API Dados RapidAPI key is required.")
    zone = ZoneInfo(timezone_name)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    current = current.astimezone(timezone.utc)
    observed_at = current.isoformat()

    matches: list[dict[str, Any]] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    for _ in range(MAX_PAGES):
        params = {"date": match_date, "timezone": timezone_name, "status": "scheduled", "limit": PAGE_SIZE}
        if cursor:
            params["cursor"] = cursor
        payload = _get_json(f"{BASE_URL}/v1/matches?{urlencode(params)}", api_key=api_key, timeout=timeout, opener=opener)
        rows = payload.get("data")
        if not isinstance(rows, list):
            raise ProviderUnavailable("API Dados match response is not a list.")
        matches.extend(row for row in rows if isinstance(row, dict))
        paging = payload.get("paging") or {}
        next_cursor = paging.get("next_cursor") if isinstance(paging, dict) else None
        if not next_cursor:
            break
        next_cursor = str(next_cursor)
        if next_cursor in seen_cursors:
            raise ProviderUnavailable("API Dados repeated a pagination cursor.")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    else:
        raise ProviderUnavailable("API Dados pagination limit reached before all fixtures were read.")

    if len(matches) > MAX_PREDICTIONS_PER_DATE:
        raise ProviderUnavailable(
            f"API Dados returned {len(matches)} scheduled fixtures for {match_date}, exceeding the safe per-date request budget of {MAX_PREDICTIONS_PER_DATE}."
        )

    output: list[dict[str, Any]] = []
    for match in matches:
        if match.get("status") != "scheduled":
            continue
        match_id = match.get("id")
        kickoff_value = match.get("kickoff_at")
        home = match.get("home_team")
        away = match.get("away_team")
        competition = match.get("competition")
        if not isinstance(match_id, str) or not all(isinstance(x, dict) for x in (home, away, competition)):
            continue
        try:
            kickoff = datetime.fromisoformat(str(kickoff_value).replace("Z", "+00:00"))
        except ValueError:
            continue
        if kickoff.tzinfo is None or kickoff.astimezone(zone).date() != target_date or kickoff <= current:
            continue
        names = (competition.get("name"), home.get("name"), away.get("name"))
        if not all(isinstance(name, str) and name.strip() for name in names):
            continue

        try:
            prediction_payload = _get_json(
                f"{BASE_URL}/v1/matches/{match_id}/prediction",
                api_key=api_key, timeout=timeout, opener=opener,
            )
        except PredictionNotReady:
            continue
        prediction = prediction_payload.get("data")
        scores = prediction.get("most_likely_scores") if isinstance(prediction, dict) else None
        if not isinstance(scores, list):
            continue
        valid_scores = [
            item for item in scores
            if isinstance(item, dict)
            and isinstance(item.get("score"), str)
            and _SCORE_RE.fullmatch(item["score"])
            and isinstance(item.get("probability"), (int, float))
            and isfinite(float(item["probability"]))
            and 0 <= float(item["probability"]) <= 1
        ]
        if not valid_scores:
            continue
        computed_at = prediction.get("computed_at")
        if not isinstance(computed_at, str) or not computed_at.strip():
            continue
        best = max(valid_scores, key=lambda item: float(item["probability"]))
        output.append({
            "provider_id": PROVIDER_ID,
            "provider_prediction_id": match_id,
            "provider_fixture_id": match_id,
            "competition": names[0],
            "match_date": match_date,
            "kickoff_time": kickoff.astimezone(timezone.utc).isoformat(),
            "home_team": names[1],
            "away_team": names[2],
            "predicted_score": best["score"],
            "predicted_score_probability": float(best["probability"]),
            "observed_at": observed_at,
            "provider_updated_at": computed_at,
            "source_url": "https://www.apidadosfutebol.com/en-gb/solutions/football-predictions-api",
            "attribution_url": "https://www.apidadosfutebol.com/en-us",
        })
    return output
