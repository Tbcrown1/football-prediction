"""OpenFootball CC0 dataset adapter.

This adapter consumes factual fixtures/results only. It never reads prediction
content from third-party forecasting sites. Upstream data is volunteer-maintained,
so callers must enforce freshness and coverage gates before publishing forecasts.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json
import re
from typing import Any
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class SourceSpec:
    competition: str
    season: str
    url: str
    format: str


def _season_label(start_year: int) -> str:
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def default_sources(today: date | None = None) -> list[SourceSpec]:
    """Return a small, explicit starter catalogue of CC0 datasets.

    European JSON sources cover current and recent seasons. Nigeria's available
    text datasets are included as historical training data; they are not treated
    as current fixtures unless the source itself contains future-dated matches.
    """
    today = today or date.today()
    start_year = today.year if today.month >= 7 else today.year - 1
    leagues = [
        ("English Premier League", "en.1"),
        ("English Championship", "en.2"),
        ("German Bundesliga", "de.1"),
        ("Spanish La Liga", "es.1"),
        ("Italian Serie A", "it.1"),
        ("French Ligue 1", "fr.1"),
        ("Dutch Eredivisie", "nl.1"),
        ("Portuguese Primeira Liga", "pt.1"),
    ]
    sources: list[SourceSpec] = []
    for year in range(start_year - 3, start_year + 1):
        season = _season_label(year)
        for competition, code in leagues:
            sources.append(SourceSpec(
                competition=competition,
                season=season,
                url=f"https://raw.githubusercontent.com/openfootball/football.json/master/{season}/{code}.json",
                format="json",
            ))

    for year in (2023, 2024, 2025):
        season = _season_label(year)
        sources.append(SourceSpec(
            competition="Nigeria Professional Football League",
            season=season,
            url=f"https://raw.githubusercontent.com/openfootball/world/master/africa/nigeria/{season}_ng1.txt",
            format="football_txt",
        ))
    return sources


def fetch_source(url: str, timeout: int = 25) -> str:
    request = Request(
        url,
        headers={"User-Agent": "FootballPredictionEngine/0.1 (public-dataset-ingestion)"},
    )
    with urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"Source returned HTTP {response.status}: {url}")
        return response.read().decode("utf-8-sig")


def _match_record(
    *, competition: str, season: str, source_url: str, match_date: str,
    home: str, away: str, home_goals: int | None, away_goals: int | None,
    kickoff_time: str | None = None,
) -> dict[str, Any]:
    identity = "|".join((competition, season, match_date, home, away))
    return {
        "match_id": sha256(identity.encode("utf-8")).hexdigest()[:24],
        "competition": competition,
        "season": season,
        "match_date": match_date,
        "kickoff_time": kickoff_time,
        "home_team": home.strip(),
        "away_team": away.strip(),
        "home_goals": home_goals,
        "away_goals": away_goals,
        "source": "openfootball",
        "source_url": source_url,
    }


def parse_openfootball_json(raw: str, spec: SourceSpec) -> list[dict[str, Any]]:
    payload = json.loads(raw)
    rows: list[dict[str, Any]] = []
    for match in payload.get("matches", []):
        match_date = match.get("date")
        home, away = match.get("team1"), match.get("team2")
        if not match_date or not home or not away:
            continue
        score = match.get("score")
        full_time = score.get("ft") if isinstance(score, dict) else None
        home_goals = away_goals = None
        if (
            isinstance(full_time, list) and len(full_time) == 2
            and all(type(value) is int and value >= 0 for value in full_time)
        ):
            home_goals, away_goals = full_time
        rows.append(_match_record(
            competition=spec.competition,
            season=spec.season,
            source_url=spec.url,
            match_date=str(match_date),
            home=str(home),
            away=str(away),
            home_goals=home_goals,
            away_goals=away_goals,
            kickoff_time=match.get("time"),
        ))
    return rows


_DATE_LONG = re.compile(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+[A-Z][a-z]{2}\s+\d{1,2}\s+\d{4}$")
_DATE_SHORT = re.compile(r"^(\d{1,2})\.(\d{1,2})\.$")
_MATCH = re.compile(
    r"^(.+?)\s+v\s+(.+?)(?:\s+(\d{1,2})\s*-\s*(\d{1,2})(?:\s+\(\d{1,2}\s*-\s*\d{1,2}\))?)?$"
)
_TIME_PREFIX = re.compile(r"^(\d{1,2}:\d{2})\s+(.+)$")


def parse_football_txt(raw: str, spec: SourceSpec) -> list[dict[str, Any]]:
    """Parse OpenFootball's dated, plain-text match schedule format."""
    season_start = int(spec.season.split("-")[0])
    current_date: str | None = None
    rows: list[dict[str, Any]] = []

    for original in raw.splitlines():
        line = original.strip()
        if not line or line.startswith("#") or line.startswith("=") or line.startswith("▪"):
            continue

        if _DATE_LONG.match(line):
            try:
                current_date = datetime.strptime(line, "%a %b %d %Y").date().isoformat()
            except ValueError:
                current_date = None
            continue

        short_date = _DATE_SHORT.match(line)
        if short_date:
            day, month = map(int, short_date.groups())
            year = season_start if month >= 7 else season_start + 1
            try:
                current_date = date(year, month, day).isoformat()
            except ValueError:
                current_date = None
            continue

        if current_date is None:
            continue

        kickoff_time = None
        time_match = _TIME_PREFIX.match(line)
        if time_match:
            kickoff_time, line = time_match.groups()

        match = _MATCH.match(line)
        if not match:
            continue
        home, away, home_goals, away_goals = match.groups()
        if not home.strip() or not away.strip():
            continue
        rows.append(_match_record(
            competition=spec.competition,
            season=spec.season,
            source_url=spec.url,
            match_date=current_date,
            home=home.strip(),
            away=away.strip(),
            home_goals=int(home_goals) if home_goals is not None else None,
            away_goals=int(away_goals) if away_goals is not None else None,
            kickoff_time=kickoff_time,
        ))
    return rows


def parse_source(raw: str, spec: SourceSpec) -> list[dict[str, Any]]:
    if spec.format == "json":
        return parse_openfootball_json(raw, spec)
    if spec.format == "football_txt":
        return parse_football_txt(raw, spec)
    raise ValueError(f"Unsupported source format: {spec.format}")


def source_checksum(raw: str) -> str:
    return sha256(raw.encode("utf-8")).hexdigest()
