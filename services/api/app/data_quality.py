
"""Fixture identity and factual-data quality checks.

These checks are deliberately conservative: ambiguous fixture identities or
conflicting final scores are excluded from forecast generation, never guessed.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import re
from typing import Any, Iterable


def _get(row: Any, key: str):
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        return getattr(row, key, None)


def _normalise_name(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


def _valid_score(hg: Any, ag: Any) -> bool:
    """Accept only two non-negative, genuine integer football scores."""
    return (
        type(hg) is int
        and type(ag) is int
        and hg >= 0
        and ag >= 0
    )


def fixture_key(row: Any) -> tuple[str, str, str, str] | None:
    competition = _normalise_name(_get(row, "competition"))
    match_date = str(_get(row, "match_date") or "").strip()
    home = _normalise_name(_get(row, "home_team"))
    away = _normalise_name(_get(row, "away_team"))
    try:
        date.fromisoformat(match_date)
    except (TypeError, ValueError):
        return None
    if not all((competition, home, away)) or home == away:
        return None
    return competition, match_date, home, away


def _reschedule_key(row: Any) -> tuple[str, str, str, str] | None:
    """Identify a home/away pairing within a competition season, ignoring date."""
    competition = _normalise_name(_get(row, "competition"))
    season = _normalise_name(_get(row, "season"))
    home = _normalise_name(_get(row, "home_team"))
    away = _normalise_name(_get(row, "away_team"))
    if not all((competition, season, home, away)) or home == away:
        return None
    return competition, season, home, away


def _possible_rescheduled_keys(rows: Iterable[Any]) -> set[tuple[str, str, str, str]]:
    dates_by_pair: dict[tuple[str, str, str, str], set[str]] = defaultdict(set)
    for row in rows:
        key = _reschedule_key(row)
        match_date = str(_get(row, "match_date") or "").strip()
        if key is not None:
            try:
                date.fromisoformat(match_date)
            except ValueError:
                continue
            dates_by_pair[key].add(match_date)
    return {key for key, dates in dates_by_pair.items() if len(dates) > 1}


def audit_match_data(matches: Iterable[Any], *, forecast_date: str) -> dict[str, Any]:
    """Summarise coverage and flag duplicate/conflicting factual fixtures."""
    rows = list(matches)
    groups: dict[tuple[str, str, str, str], list[Any]] = defaultdict(list)
    invalid_identity = 0
    invalid_score = 0
    completed = upcoming = 0
    by_competition: dict[str, Counter] = defaultdict(Counter)

    for row in rows:
        key = fixture_key(row)
        if key is None:
            invalid_identity += 1
            continue

        groups[key].append(row)
        hg, ag = _get(row, "home_goals"), _get(row, "away_goals")

        if (hg is None) != (ag is None) or (
            hg is not None and not _valid_score(hg, ag)
        ):
            invalid_score += 1
        elif hg is not None:
            completed += 1
        elif key[1] > forecast_date:
            upcoming += 1

        by_competition[key[0]][str(_get(row, "season") or "unknown")] += 1

    duplicate_groups = []
    conflicting_groups = []
    reschedule_keys = _possible_rescheduled_keys(rows)
    rescheduled_groups = []

    reschedule_rows: dict[tuple[str, str, str, str], list[Any]] = defaultdict(list)
    for row in rows:
        reschedule_key = _reschedule_key(row)
        if reschedule_key is not None:
            reschedule_rows[reschedule_key].append(row)

    for key in sorted(reschedule_keys):
        group = reschedule_rows[key]
        rescheduled_groups.append({
            "competition": key[0],
            "season": key[1],
            "home_team": key[2],
            "away_team": key[3],
            "dates": sorted({str(_get(row, "match_date")) for row in group}),
            "records": len(group),
        })

    for key, group in groups.items():
        if len(group) < 2:
            continue

        scores = {
            (_get(row, "home_goals"), _get(row, "away_goals"))
            for row in group
            if _get(row, "home_goals") is not None
            and _get(row, "away_goals") is not None
        }

        item = {
            "competition": key[0],
            "match_date": key[1],
            "home_team": key[2],
            "away_team": key[3],
            "records": len(group),
        }
        duplicate_groups.append(item)

        has_unplayed_record = any(
            _get(row, "home_goals") is None
            and _get(row, "away_goals") is None
            for row in group
        )

        if len(scores) > 1 or (scores and has_unplayed_record):
            conflicting_groups.append(item)

    return {
        "total_records": len(rows),
        "valid_fixture_groups": len(groups),
        "duplicate_fixture_groups": len(duplicate_groups),
        "conflicting_result_groups": len(conflicting_groups),
        "possible_rescheduled_fixture_groups": len(rescheduled_groups),
        "invalid_fixture_identity_records": invalid_identity,
        "invalid_score_records": invalid_score,
        "completed_records": completed,
        "future_unplayed_records": upcoming,
        "competition_season_counts": {
            competition: dict(seasons)
            for competition, seasons in sorted(by_competition.items())
        },
        "duplicate_groups": duplicate_groups,
        "conflicting_groups": conflicting_groups,
        "possible_rescheduled_groups": rescheduled_groups,
        "forecast_date": forecast_date,
    }


def kickoff_is_after(value: Any, now: datetime) -> bool:
    """True only for a timezone-aware kickoff that is still ahead."""
    try:
        kickoff = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return False
    return kickoff.tzinfo is not None and kickoff > now


def stale_competitions(
    matches: Iterable[Any], *, forecast_date: str, max_lag_days: int = 10,
    sample: int = 20,
) -> set[str]:
    """Competitions whose recent played fixtures mostly have no result.

    Fetch time says nothing about whether the upstream file is maintained. A
    few postponed matches are tolerated; a missing block of results is not.
    """
    cutoff = (date.fromisoformat(forecast_date) - timedelta(days=max_lag_days)).isoformat()
    seasons: dict[str, str] = {}
    rows = list(matches)
    for row in rows:
        competition, season = _get(row, "competition"), str(_get(row, "season") or "")
        if competition and season > seasons.get(competition, ""):
            seasons[competition] = season

    stale = set()
    for competition, season in seasons.items():
        due = sorted(
            (
                (str(_get(row, "match_date")), _get(row, "home_goals") is not None)
                for row in rows
                if _get(row, "competition") == competition
                and str(_get(row, "season") or "") == season
                and str(_get(row, "match_date")) <= cutoff
            ),
            reverse=True,
        )[:sample]
        if due and sum(has_result for _, has_result in due) * 2 < len(due):
            stale.add(competition)
    return stale


def select_unique_upcoming(
    matches: Iterable[Any], *, forecast_date: str, now: datetime | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Deduplicate exact repeats and exclude conflicts/malformed/past fixtures.

    Current-day fixtures are intentionally withheld because source kickoff
    timestamps do not carry a guaranteed timezone contract.
    """
    rows = list(matches)
    audit = audit_match_data(rows, forecast_date=forecast_date)

    conflicts = {
        (
            item["competition"],
            item["match_date"],
            item["home_team"],
            item["away_team"],
        )
        for item in audit["conflicting_groups"]
    }
    rescheduled = _possible_rescheduled_keys(rows)

    grouped: dict[tuple[str, str, str, str], list[Any]] = defaultdict(list)

    for row in rows:
        key = fixture_key(row)
        if key is not None:
            grouped[key].append(row)

    selected = []
    excluded_conflicts = excluded_duplicates = excluded_invalid = 0
    excluded_reschedules = 0

    for row in rows:
        key = fixture_key(row)

        if key is None:
            excluded_invalid += 1
            continue

        group = grouped[key]
        if _reschedule_key(row) in rescheduled:
            excluded_reschedules += 1
            continue

        if key in conflicts:
            excluded_conflicts += 1
            continue

        if row is not group[0]:
            excluded_duplicates += 1
            continue

        if key[1] < forecast_date or (
            key[1] == forecast_date
            and not (now and kickoff_is_after(_get(row, "kickoff_time"), now))
        ):
            continue

        if (
            _get(row, "home_goals") is not None
            or _get(row, "away_goals") is not None
        ):
            continue

        if not _get(row, "match_id"):
            excluded_invalid += 1
            continue

        selected.append(
            dict(row) if isinstance(row, dict) else {
                field: _get(row, field)
                for field in (
                    "match_id", "competition", "season", "match_date",
                    "kickoff_time", "home_team", "away_team",
                    "home_goals", "away_goals",
                )
            }
        )

    selected.sort(
        key=lambda row: (
            row.get("match_date", ""),
            row.get("kickoff_time") or "99:99",
            row.get("competition", ""),
            row.get("home_team", ""),
            row.get("away_team", ""),
        )
    )

    audit["selection_exclusions"] = {
        "conflicting_fixtures": excluded_conflicts,
        "possible_reschedules": excluded_reschedules,
        "duplicate_records": excluded_duplicates,
        "invalid_records": excluded_invalid,
        "same_day_or_past_or_settled": max(
            0,
            len(rows) - len(selected)
            - excluded_conflicts - excluded_reschedules
            - excluded_duplicates - excluded_invalid,
        ),
    }

    return selected, audit


def filter_fresh_source_fixtures(
    matches: Iterable[Any], sources: Iterable[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Keep only upcoming rows represented by each source's latest successful snapshot.

    Historical completed matches remain available to the training pipeline;
    this filter is intended for upcoming fixture candidates only.
    """
    source_rows = list(sources)
    fresh_sources = {
        row.get("source_url"): row
        for row in source_rows
        if row.get("fresh") is True and row.get("source_url")
    }
    fresh_urls = set(fresh_sources)
    all_urls = {
        row.get("source_url")
        for row in source_rows
        if row.get("source_url")
    }

    rows = list(matches)
    eligible = []
    stale_or_unknown = 0
    not_in_latest_snapshot = 0

    for row in rows:
        source_url = _get(row, "source_url")
        if source_url not in fresh_urls:
            stale_or_unknown += 1
            continue

        current_checksum = fresh_sources[source_url].get("checksum")
        row_checksum = _get(row, "source_checksum")
        if current_checksum and row_checksum != current_checksum:
            not_in_latest_snapshot += 1
            continue

        eligible.append(
            dict(row) if isinstance(row, dict) else {
                field: _get(row, field)
                for field in (
                    "match_id", "competition", "season", "match_date",
                    "kickoff_time", "home_team", "away_team",
                    "home_goals", "away_goals", "source", "source_url",
                    "source_checksum",
                )
            }
        )

    return eligible, {
        "source_count": len(source_rows),
        "fresh_source_count": len(fresh_urls),
        "known_source_count": len(all_urls),
        "fixture_records_considered": len(eligible),
        "fixture_records_with_stale_or_unknown_source": stale_or_unknown,
        "fixture_records_not_in_latest_source_snapshot": not_in_latest_snapshot,
        "fresh_source_urls": sorted(fresh_urls),
        "blocked": not bool(fresh_urls),
    }


def rank_fixtures_by_history(
    fixtures: Iterable[dict[str, Any]], history: Iterable[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Prioritise fixtures with deeper strictly pre-match home/away samples."""
    history_rows = list(history)

    def rank(fixture: dict[str, Any]):
        competition = _get(fixture, "competition")
        match_date = _get(fixture, "match_date")
        home = _get(fixture, "home_team")
        away = _get(fixture, "away_team")

        prior = [
            row for row in history_rows
            if _get(row, "competition") == competition
            and _get(row, "match_date") < match_date
            and _get(row, "home_goals") is not None
            and _get(row, "away_goals") is not None
        ]

        home_sample = sum(
            1 for row in prior if _get(row, "home_team") == home
        )
        away_sample = sum(
            1 for row in prior if _get(row, "away_team") == away
        )

        return (
            -min(home_sample, away_sample),
            -(home_sample + away_sample),
            -len(prior),
            str(_get(fixture, "match_date") or ""),
            str(_get(fixture, "kickoff_time") or "99:99"),
            str(_get(fixture, "competition") or ""),
            str(_get(fixture, "home_team") or ""),
            str(_get(fixture, "away_team") or ""),
        )

    return sorted(list(fixtures), key=rank)


def unique_completed_history(matches: Iterable[Any]) -> list[dict[str, Any]]:
    """Return one trustworthy completed row per fixture identity.

    Repeated identical scores are collapsed. Conflicting scores, mixed
    scheduled/settled records, malformed scores and invalid identities are
    excluded so duplicate ingestion cannot overweight model training.
    """
    rows = list(matches)
    rescheduled = _possible_rescheduled_keys(rows)
    groups: dict[tuple[str, str, str, str], list[Any]] = defaultdict(list)

    for row in rows:
        key = fixture_key(row)
        if key is not None:
            groups[key].append(row)

    result = []

    for key, group in groups.items():
        if _reschedule_key(group[0]) in rescheduled:
            continue
        scores = set()
        invalid = False

        for row in group:
            hg, ag = _get(row, "home_goals"), _get(row, "away_goals")

            if hg is None and ag is None:
                invalid = True
                break

            if not _valid_score(hg, ag):
                invalid = True
                break

            scores.add((hg, ag))

        if invalid or len(scores) != 1:
            continue

        row = group[0]

        result.append(
            dict(row) if isinstance(row, dict) else {
                field: _get(row, field)
                for field in (
                    "match_id", "competition", "season", "match_date",
                    "kickoff_time", "home_team", "away_team",
                    "home_goals", "away_goals",
                )
            }
        )

    return sorted(
        result,
        key=lambda row: (
            row.get("match_date", ""),
            row.get("competition", ""),
            row.get("home_team", ""),
            row.get("away_team", ""),
        ),
    )
