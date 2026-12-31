"""Optional current-season facts from football-data.org (free registered token).

Only fixtures, kickoff times and full-time scores are read. Team names are
mapped onto the names already used in the historical data; if any team cannot
be mapped safely, the whole league is rejected and the other source is kept.

Attribution is required: "Football data provided by the Football-Data.org API".
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import json
import re
import time
from typing import Any, Iterable
import unicodedata
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.time_utils import WAT

SOURCE = "football-data.org"
BASE_URL = "https://api.football-data.org/v4/competitions"
LEAGUES = {
    "English Premier League": "PL",
    "English Championship": "ELC",
    "German Bundesliga": "BL1",
    "Spanish La Liga": "PD",
    "Italian Serie A": "SA",
    "French Ligue 1": "FL1",
    "Dutch Eredivisie": "DED",
    "Portuguese Primeira Liga": "PPL",
}
_NOISE = {
    "fc", "afc", "cf", "sc", "ac", "as", "ss", "ssc", "sv", "rc", "ud", "cd",
    "sd", "rcd", "ca", "club", "de", "us", "usc", "bc", "calcio", "1",
}
# football-data.org short or long name -> historical name, for cases that token
# matching cannot decide.
ALIASES = {
    "atleti": "Atlético Madrid",
    "barca": "FC Barcelona",
    "man city": "Manchester City FC",
    "man united": "Manchester United FC",
    "nottingham": "Nottingham Forest FC",
    "wolverhampton": "Wolverhampton Wanderers FC",
}


class SourceError(RuntimeError):
    pass


def source_url(code: str, season_year: int) -> str:
    return f"{BASE_URL}/{code}/matches?season={season_year}"


def _tokens(name: str) -> frozenset[str]:
    plain = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", plain.casefold())
    kept = [w for w in words if w not in _NOISE and not re.fullmatch(r"(18|19|20)\d\d", w)]
    return frozenset(kept or words)


def resolve_team(
    team: dict[str, Any], known: Iterable[str], *, exact_only: bool = False
) -> str | None:
    """Return the single historical name matching this team, else None."""
    known = sorted(set(known))
    names = [str(team.get(key) or "") for key in ("name", "shortName")]
    for name in names:
        alias = ALIASES.get(name.casefold())
        if alias in known:
            return alias
    for name in names:
        if name in known:
            return name
    tests = [lambda wanted, have: wanted == have]
    if not exact_only:
        tests.append(lambda wanted, have: wanted <= have or have <= wanted)
    for test in tests:
        for name in names:
            wanted = _tokens(name)
            if not wanted:
                continue
            matches = [item for item in known if test(wanted, _tokens(item))]
            if len(matches) == 1:
                return matches[0]
    return None


def resolve_league(teams: list[dict[str, Any]], known: Iterable[str]) -> tuple[dict, list]:
    """Map every team; certain matches claim their names before looser ones."""
    available = set(known)
    resolved: dict[str, str] = {}
    for exact_only in (True, False):
        for team in teams:
            if team["name"] in resolved:
                continue
            found = resolve_team(team, available, exact_only=exact_only)
            if found is not None:
                resolved[team["name"]] = found
                available.discard(found)
    return resolved, sorted({t["name"] for t in teams if t["name"] not in resolved})


def parse_matches(
    raw: str, *, competition: str, season: str, url: str, known_teams: Iterable[str]
) -> list[dict[str, Any]]:
    known = list(known_teams)
    payload = json.loads(raw)
    usable = [
        match for match in payload.get("matches", [])
        # Postponed, cancelled, suspended and awarded matches are left out.
        if match.get("status") in {"SCHEDULED", "TIMED", "FINISHED", "IN_PLAY", "PAUSED"}
        and (match.get("homeTeam") or {}).get("name")
        and (match.get("awayTeam") or {}).get("name")
    ]
    teams = {
        match[side]["name"]: match[side]
        for match in usable for side in ("homeTeam", "awayTeam")
    }
    resolved, unmapped = resolve_league(list(teams.values()), known)
    if unmapped:
        raise SourceError(
            f"{competition}: cannot safely map teams {unmapped}. Add them to ALIASES."
        )
    rows = []
    for match in usable:
        status = match["status"]
        names = [resolved[match[side]["name"]] for side in ("homeTeam", "awayTeam")]
        if len(names) != 2 or not match.get("utcDate"):
            continue
        kickoff = datetime.fromisoformat(match["utcDate"].replace("Z", "+00:00"))
        match_date = kickoff.astimezone(WAT).date().isoformat()
        full_time = (match.get("score") or {}).get("fullTime") or {}
        home_goals = away_goals = None
        if status == "FINISHED":
            values = (full_time.get("home"), full_time.get("away"))
            if all(type(v) is int and v >= 0 for v in values):
                home_goals, away_goals = values
        identity = "|".join((competition, season, match_date, *names))
        rows.append({
            "match_id": sha256(identity.encode("utf-8")).hexdigest()[:24],
            "competition": competition,
            "season": season,
            "match_date": match_date,
            # SCHEDULED matches carry a placeholder time.
            "kickoff_time": None if status == "SCHEDULED" else kickoff.isoformat(),
            "home_team": names[0],
            "away_team": names[1],
            "home_goals": home_goals,
            "away_goals": away_goals,
            "source": SOURCE,
            "source_url": url,
        })
    if not rows:
        raise SourceError(f"{competition}: no usable matches returned.")
    return rows


def fetch(url: str, token: str, *, opener=urlopen, sleep=time.sleep) -> str:
    request = Request(url, headers={"X-Auth-Token": token})
    for attempt in (1, 2):
        try:
            with opener(request, timeout=25) as response:
                return response.read().decode("utf-8")
        except HTTPError as exc:
            if exc.code == 429 and attempt == 1:
                sleep(65)  # free tier: 10 calls a minute
                continue
            raise SourceError(f"football-data.org returned HTTP {exc.code}.") from None
    raise SourceError("football-data.org request failed.")
