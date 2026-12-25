"""Official Betminer v4 exact-score prediction API adapter."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from typing import Any, Callable
from zoneinfo import ZoneInfo
import json
import re

BASE_URL = "https://betminer.p.rapidapi.com"
PROVIDER_ID = "betminer"
RAPIDAPI_HOST = "betminer.p.rapidapi.com"
PAGE_SIZE = 1000
MAX_PAGES = 20
_SCORE_RE = re.compile(r"^(0|[1-9][0-9]*)-(0|[1-9][0-9]*)$")


class ProviderUnavailable(RuntimeError):
    """The provider could not supply a complete, valid response."""


class PredictionNotReady(RuntimeError):
    """The provider has no prediction for this fixture yet."""


def _get_json(url: str, *, api_key: str, timeout: int, opener: Callable[..., Any]) -> dict[str, Any]:
    request = Request(url, headers={
        "Accept": "application/json",
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": RAPIDAPI_HOST,
    })
    try:
        with opener(request, timeout=timeout) as response:
            if response.status != 200:
                raise ProviderUnavailable(f"Betminer returned HTTP {response.status}.")
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 404:
            raise PredictionNotReady("Betminer has no prediction for this fixture yet.") from exc
        raise ProviderUnavailable(f"Betminer request failed with HTTP {exc.code}.") from exc
    except (URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderUnavailable("Betminer request failed.") from exc
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ProviderUnavailable("Betminer returned an unsuccessful or invalid response.")
    return payload


def _utc_dates_for_local_day(target_date: date, zone: ZoneInfo) -> list[str]:
    local_start = datetime.combine(target_date, time.min, tzinfo=zone)
    local_end = local_start + timedelta(days=1)
    first = local_start.astimezone(timezone.utc).date()
    last = (local_end - timedelta(microseconds=1)).astimezone(timezone.utc).date()
    days = []
    current = first
    while current <= last:
        days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def fetch_predictions_for_date(
    match_date: str,
    *,
    api_key: str,
    now: datetime | None = None,
    timezone_name: str = "Africa/Lagos",
    timeout: int = 15,
    opener: Callable[..., Any] = urlopen,
    target_fixtures: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Fetch raw-model correct-score selections for a selected local calendar date."""
    target_date = date.fromisoformat(match_date)
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("Betminer RapidAPI key is required.")
    zone = ZoneInfo(timezone_name)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    current = current.astimezone(timezone.utc)
    observed_at = current.isoformat()

    events: dict[str, dict[str, Any]] = {}
    for utc_date in _utc_dates_for_local_day(target_date, zone):
        cursor: str | None = None
        seen_cursors: set[str] = set()
        for _ in range(MAX_PAGES):
            params = {"date": utc_date, "limit": PAGE_SIZE}
            if cursor:
                params["cursor"] = cursor
            payload = _get_json(
                f"{BASE_URL}/bm/v4/football/events?{urlencode(params)}",
                api_key=api_key, timeout=timeout, opener=opener,
            )
            rows = payload.get("data")
            if not isinstance(rows, list):
                raise ProviderUnavailable("Betminer events response is not a list.")
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("event_id"), str):
                    events[row["event_id"]] = row
            meta = payload.get("meta") or {}
            next_cursor = meta.get("next_cursor") if isinstance(meta, dict) else None
            if not next_cursor:
                break
            cursor = str(next_cursor)
            if cursor in seen_cursors:
                raise ProviderUnavailable("Betminer repeated a pagination cursor.")
            seen_cursors.add(cursor)
        else:
            raise ProviderUnavailable("Betminer pagination limit reached before all fixtures were read.")

    def normalize(value: Any) -> str:
        return " ".join(str(value or "").casefold().split())

    target_keys = None if target_fixtures is None else {
        (normalize(row.get("competition")), normalize(row.get("match_date")),
         normalize(row.get("home_team")), normalize(row.get("away_team")))
        for row in target_fixtures
    }
    output: list[dict[str, Any]] = []
    for event_id, event in events.items():
        if event.get("status") != "scheduled":
            continue
        try:
            kickoff = datetime.fromisoformat(str(event.get("start_time")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if kickoff.tzinfo is None or kickoff.astimezone(zone).date() != target_date or kickoff <= current:
            continue
        competition = event.get("competition")
        home = event.get("home")
        away = event.get("away")
        if not all(isinstance(item, dict) for item in (competition, home, away)):
            continue
        names = (competition.get("name"), home.get("name"), away.get("name"))
        if not all(isinstance(name, str) and name.strip() for name in names):
            continue
        if target_keys is not None and (
            normalize(names[0]), normalize(match_date), normalize(names[1]), normalize(names[2])
        ) not in target_keys:
            continue

        try:
            payload = _get_json(
                f"{BASE_URL}/bm/v4/football/events/{event_id}/probs",
                api_key=api_key, timeout=timeout, opener=opener,
            )
        except PredictionNotReady:
            continue
        data = payload.get("data")
        if not isinstance(data, dict) or data.get("model_source") != "raw":
            continue
        markets = data.get("markets")
        score_market = markets.get("CS") if isinstance(markets, dict) else None
        if not isinstance(score_market, list):
            continue
        valid_scores = [
            item for item in score_market
            if isinstance(item, dict)
            and isinstance(item.get("selection"), str)
            and _SCORE_RE.fullmatch(item["selection"])
            and isinstance(item.get("model_prob"), (int, float))
            and isfinite(float(item["model_prob"]))
            and 0 <= float(item["model_prob"]) <= 1
        ]
        if not valid_scores:
            continue
        generated_at = (payload.get("meta") or {}).get("generated_at")
        if not isinstance(generated_at, str) or not generated_at.strip():
            continue
        best = max(valid_scores, key=lambda item: float(item["model_prob"]))
        output.append({
            "provider_id": PROVIDER_ID,
            "provider_prediction_id": event_id,
            "provider_fixture_id": event_id,
            "competition": names[0],
            "match_date": match_date,
            "kickoff_time": kickoff.astimezone(timezone.utc).isoformat(),
            "home_team": names[1],
            "away_team": names[2],
            "predicted_score": best["selection"],
            "predicted_score_probability": float(best["model_prob"]),
            "observed_at": observed_at,
            "provider_updated_at": generated_at,
            "model_source": "raw",
            "source_url": "https://betminer.co.uk/documentation/",
            "attribution_url": "https://betminer.co.uk/",
        })
    return output
