"""Separate settlement job for independent boards using trusted factual results."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

from app.independent_predictions import FixtureIdentity
from app.independent_storage import (
    initialize_independent_storage,
    list_agreement_publications,
    list_high_confidence_snapshots,
    list_independent_settlements,
    save_independent_settlement,
)
from app.data_quality import unique_completed_history
from app.storage import connect, initialize, load_matches, source_health

# Reviewed competition-name equivalences between the current OpenFootball and provider catalogues.
_COMPETITION_ALIASES = {
    "english premier league": "premier league",
    "premier league": "premier league",
    "german bundesliga": "bundesliga",
    "bundesliga": "bundesliga",
    "spanish la liga": "la liga",
    "la liga": "la liga",
    "italian serie a": "serie a",
    "serie a": "serie a",
    "french ligue 1": "ligue 1",
    "ligue 1": "ligue 1",
    "dutch eredivisie": "eredivisie",
    "eredivisie": "eredivisie",
    "portuguese primeira liga": "liga portugal",
    "liga portugal": "liga portugal",
}


def _result_fixture_key(row: Mapping[str, Any]) -> str | None:
    competition = str(row.get("competition") or "").casefold().strip()
    canonical_competition = _COMPETITION_ALIASES.get(competition, competition)
    normalized = {**dict(row), "competition": canonical_competition}
    try:
        identity = FixtureIdentity.from_mapping(normalized)
    except (TypeError, ValueError):
        return None
    return "|".join((identity.competition, identity.match_date, identity.home_team, identity.away_team))


def _outcome(home_goals: int, away_goals: int) -> str:
    return "home" if home_goals > away_goals else "draw" if home_goals == away_goals else "away"


def settle_for_date(
    connection,
    match_date: str,
    trusted_results: Iterable[Mapping[str, Any]],
    *,
    now: datetime,
    dry_run: bool = False,
) -> dict[str, int]:
    """Settle latest snapshots only when a trusted completed result is available."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    results = list(trusted_results)
    by_match_id = {
        str(row.get("match_id")): row for row in results
        if row.get("match_id") and type(row.get("home_goals")) is int and type(row.get("away_goals")) is int
    }
    by_fixture: dict[str, list[Mapping[str, Any]]] = {}
    for row in results:
        if type(row.get("home_goals")) is not int or type(row.get("away_goals")) is not int:
            continue
        key = _result_fixture_key(row)
        if key:
            by_fixture.setdefault(key, []).append(row)

    agreements = list_agreement_publications(connection, match_date)
    latest_agreements: dict[str, Mapping[str, Any]] = {}
    for item in agreements:
        if item.get("publication_status", "published") == "withdrawn":
            continue
        key = str(item.get("fixture_key") or "")
        if key and (key not in latest_agreements or int(item.get("version", 0)) > int(latest_agreements[key].get("version", 0))):
            latest_agreements[key] = item

    high_confidence = list_high_confidence_snapshots(connection, match_date)
    existing = list_independent_settlements(connection, match_date)
    latest_settlements: dict[tuple[str, str], Mapping[str, Any]] = {}
    for item in existing:
        key = (str(item.get("board_type")), str(item.get("snapshot_id")))
        if key not in latest_settlements or int(item.get("version", 0)) > int(latest_settlements[key].get("version", 0)):
            latest_settlements[key] = item

    settled = 0
    pending = 0
    would_settle = 0

    for publication in latest_agreements.values():
        snapshot_id = str(publication.get("publication_id") or "")
        candidates = by_fixture.get(str(publication.get("fixture_key") or ""), [])
        if len(candidates) != 1:
            pending += 1
            continue
        result = candidates[0]
        actual_score = f'{result["home_goals"]}-{result["away_goals"]}'
        previous = latest_settlements.get(("agreement", snapshot_id))
        if previous and previous.get("actual_score") == actual_score:
            continue
        version = int(previous.get("version", 0)) + 1 if previous else 1
        settlement = {
            "board_type": "agreement",
            "snapshot_id": snapshot_id,
            "match_date": match_date,
            "version": version,
            "settled_at": now.astimezone(timezone.utc).isoformat(),
            "actual_score": actual_score,
            "is_correct": actual_score == publication.get("agreed_score"),
            "result_source_url": result.get("source_url"),
            "result_source_checksum": result.get("source_checksum"),
        }
        if dry_run:
            would_settle += 1
        else:
            settled += int(save_independent_settlement(connection, settlement))

    for snapshot in high_confidence:
        snapshot_id = str(snapshot.get("snapshot_id") or "")
        result = by_match_id.get(str(snapshot.get("match_id") or ""))
        if result is not None and _result_fixture_key(result) != _result_fixture_key(snapshot):
            # A reused/corrupt match ID must never settle a different fixture.
            result = None
        if result is None:
            pending += 1
            continue
        actual_score = f'{result["home_goals"]}-{result["away_goals"]}'
        actual_outcome = _outcome(result["home_goals"], result["away_goals"])
        previous = latest_settlements.get(("high_confidence", snapshot_id))
        if previous and previous.get("actual_score") == actual_score:
            continue
        version = int(previous.get("version", 0)) + 1 if previous else 1
        settlement = {
            "board_type": "high_confidence",
            "snapshot_id": snapshot_id,
            "match_date": match_date,
            "version": version,
            "settled_at": now.astimezone(timezone.utc).isoformat(),
            "actual_score": actual_score,
            "actual_outcome": actual_outcome,
            "is_correct": actual_outcome == snapshot.get("selection"),
            "result_source_url": result.get("source_url"),
            "result_source_checksum": result.get("source_checksum"),
        }
        if dry_run:
            would_settle += 1
        else:
            settled += int(save_independent_settlement(connection, settlement))

    return {"settled": settled, "pending": pending, "would_settle": would_settle}


def run(*, days_back: int = 90) -> dict[str, Any]:
    import os
    if os.getenv("INDEPENDENT_BOARDS_ENABLED", "false").strip().lower() != "true":
        return {"enabled": False, "message": "Independent boards are disabled; no settlement records were written."}
    now = datetime.now(timezone.utc)
    cutoff = (now.date() - timedelta(days=max(1, min(int(days_back), 365)))).isoformat()
    connection = connect()
    try:
        initialize(connection)
        initialize_independent_storage(connection)
        matches = load_matches(connection)
        history = unique_completed_history(matches)
        fresh_urls = {
            row.get("source_url") for row in source_health(connection)
            if row.get("fresh") is True and row.get("source_url")
        }
        trusted = [
            row for row in history
            if row.get("source_url") in fresh_urls
            and row.get("match_date", "") >= cutoff
        ]
        by_date: dict[str, list[Mapping[str, Any]]] = {}
        for row in trusted:
            by_date.setdefault(str(row["match_date"]), []).append(row)
        dry_run = os.getenv("INDEPENDENT_BOARDS_DRY_RUN", "false").strip().lower() == "true"
        totals = {"dates_checked": 0, "settled": 0, "pending": 0, "would_settle": 0}
        for match_date, rows in by_date.items():
            result = settle_for_date(connection, match_date, rows, now=now, dry_run=dry_run)
            totals["dates_checked"] += 1
            totals["settled"] += result["settled"]
            totals["pending"] += result["pending"]
            totals["would_settle"] += result["would_settle"]
        return {
            **totals,
            "trusted_completed_results": len(trusted),
            "dry_run": dry_run,
            "note": "Only fresh-source, conflict-filtered completed results are used. Unmatched or ambiguous fixtures remain pending.",
        }
    finally:
        connection.close()


if __name__ == "__main__":
    print(run())
