"""Separate three-provider exact-score agreement collection and publication job."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from app.independent_predictions import FixtureIdentity, evaluate_three_source_agreement
from app.independent_storage import (
    initialize_independent_storage,
    list_agreement_publications,
    save_agreement_observations,
    save_agreement_publication,
)
from app.providers.api_dados import fetch_predictions_for_date as fetch_api_dados
from app.providers.betminer import fetch_predictions_for_date as fetch_betminer
from app.providers.exactscore_ai import fetch_predictions_for_date as fetch_exactscore_ai
from app.storage import connect, initialize

APPROVED_PROVIDERS = ("api_dados", "betminer", "exactscore_ai")
DEFAULT_TIMEZONE = "Africa/Lagos"


def _fixture_key(observation: Mapping[str, Any]) -> str:
    identity = FixtureIdentity.from_mapping(observation)
    return "|".join((identity.competition, identity.match_date, identity.home_team, identity.away_team))


def _kickoff_is_future(publication: Mapping[str, Any], now: datetime) -> bool:
    value = publication.get("kickoff_time")
    if not isinstance(value, str):
        return False
    try:
        kickoff = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        return False
    return kickoff.astimezone(timezone.utc) > now.astimezone(timezone.utc)


def _withdraw_previous(
    connection,
    previous: Mapping[str, Any] | None,
    *,
    reason: str,
    now: datetime,
    dry_run: bool,
) -> str:
    if not previous or previous.get("publication_status", "published") == "withdrawn":
        return "none"
    if previous.get("settlement_status") in {"correct", "incorrect"}:
        return "none"
    if not _kickoff_is_future(previous, now):
        return "none"
    withdrawal = {
        **dict(previous),
        "version": int(previous.get("version", 0)) + 1,
        "published_at": now.astimezone(timezone.utc).isoformat(),
        "publication_status": "withdrawn",
        "withdrawal_reason": reason,
        "withdrawn_at": now.astimezone(timezone.utc).isoformat(),
    }
    if dry_run:
        return "would_withdraw"
    return "withdrawn" if save_agreement_publication(connection, withdrawal) else "none"


def collect_and_publish(
    connection,
    match_date: str,
    *,
    api_dados_key: str | None,
    betminer_key: str | None,
    now: datetime,
    timezone_name: str = DEFAULT_TIMEZONE,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Collect all three providers and publish only unanimous pre-match scorelines."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    missing = [
        name for name, value in (
            ("API_DADOS_RAPIDAPI_KEY", api_dados_key),
            ("BETMINER_RAPIDAPI_KEY", betminer_key),
        ) if not isinstance(value, str) or not value.strip()
    ]
    if missing:
        return {
            "date": match_date, "enabled": False, "missing_secrets": missing,
            "observations_stored": 0, "agreements_evaluated": 0,
            "newly_published": 0, "message": "Provider credentials are not configured; no provider calls or publications were made.",
        }

    observations: list[dict[str, Any]] = []
    provider_errors: dict[str, str] = {}
    api_dados_rows: list[dict[str, Any]] = []
    try:
        api_dados_rows = fetch_api_dados(
            match_date, api_key=api_dados_key, now=now, timezone_name=timezone_name,
        )
        observations.extend(api_dados_rows)
    except Exception as exc:
        provider_errors["api_dados"] = f"{type(exc).__name__}: {exc}"

    # Betminer prediction calls are restricted to fixtures already returned by
    # API Dados. This bounds RapidAPI usage and avoids querying unrelated events.
    if api_dados_rows and "api_dados" not in provider_errors:
        try:
            betminer_rows = fetch_betminer(
                match_date, api_key=betminer_key, now=now, timezone_name=timezone_name,
                target_fixtures=api_dados_rows,
            )
            observations.extend(betminer_rows)
        except Exception as exc:
            provider_errors["betminer"] = f"{type(exc).__name__}: {exc}"
        try:
            exactscore_rows = fetch_exactscore_ai(
                match_date, now=now, timezone_name=timezone_name,
            )
            canonical_keys = {_fixture_key(row) for row in api_dados_rows}
            observations.extend(row for row in exactscore_rows if _fixture_key(row) in canonical_keys)
        except Exception as exc:
            provider_errors["exactscore_ai"] = f"{type(exc).__name__}: {exc}"

    stored = save_agreement_observations(connection, observations) if observations else 0
    if provider_errors:
        return {
            "date": match_date, "enabled": True,
            "provider_observation_counts": {
                provider: sum(1 for row in observations if row.get("provider_id") == provider)
                for provider in APPROVED_PROVIDERS
            },
            "observations_stored": stored, "agreements_evaluated": 0,
            "newly_published": 0, "provider_errors": provider_errors,
            "message": "At least one provider failed. Partial data was retained for audit, but publication was withheld for this run.",
        }

    by_fixture: dict[str, list[dict[str, Any]]] = {}
    for observation in observations:
        try:
            key = _fixture_key(observation)
        except (TypeError, ValueError):
            continue
        by_fixture.setdefault(key, []).append(observation)

    existing = list_agreement_publications(connection, match_date)
    latest: dict[str, dict[str, Any]] = {}
    for item in existing:
        key = str(item.get("fixture_key") or "")
        if key and (key not in latest or int(item.get("version", 0)) > int(latest[key].get("version", 0))):
            latest[key] = item

    evaluated = publishable = inserted = would_publish = 0
    withdrawn = would_withdraw = 0
    processed_keys: set[str] = set()
    withheld: dict[str, int] = {}
    for key, group in by_fixture.items():
        processed_keys.add(key)
        api_dados_fixture = next((row for row in group if row.get("provider_id") == "api_dados"), None)
        previous = latest.get(key)
        if api_dados_fixture is None:
            outcome = _withdraw_previous(
                connection, previous, reason="canonical_provider_missing_fixture",
                now=now, dry_run=dry_run,
            )
            withdrawn += int(outcome == "withdrawn")
            would_withdraw += int(outcome == "would_withdraw")
            continue
        evaluated += 1
        decision = evaluate_three_source_agreement(
            api_dados_fixture, group,
            approved_provider_ids=APPROVED_PROVIDERS,
            now=now,
            max_age_hours=24,
        )
        if not decision.publishable:
            withheld[decision.reason] = withheld.get(decision.reason, 0) + 1
            if decision.reason != "Fixture has already kicked off; pre-match publication is closed.":
                outcome = _withdraw_previous(
                    connection, previous, reason=decision.reason,
                    now=now, dry_run=dry_run,
                )
                withdrawn += int(outcome == "withdrawn")
                would_withdraw += int(outcome == "would_withdraw")
            continue
        publishable += 1
        if (
            previous
            and previous.get("publication_status", "published") != "withdrawn"
            and previous.get("agreed_score") == decision.agreed_score
        ):
            continue
        version = int(previous.get("version", 0)) + 1 if previous else 1
        providers = [
            {
                "provider_id": row["provider_id"],
                "provider_prediction_id": row.get("provider_prediction_id"),
                "provider_fixture_id": row.get("provider_fixture_id"),
                "predicted_score": row["predicted_score"],
                "probability": row.get("predicted_score_probability"),
                "observed_at": row.get("observed_at"),
                "provider_updated_at": row.get("provider_updated_at"),
                "source_url": row.get("source_url"),
                "attribution_url": row.get("attribution_url"),
            }
            for row in sorted(group, key=lambda row: row["provider_id"])
            if row.get("provider_id") in APPROVED_PROVIDERS
        ]
        publication = {
            "match_id": api_dados_fixture.get("provider_fixture_id"),
            "fixture_key": key,
            "match_date": match_date,
            "version": version,
            "published_at": now.astimezone(timezone.utc).isoformat(),
            "competition": api_dados_fixture["competition"],
            "home_team": api_dados_fixture["home_team"],
            "away_team": api_dados_fixture["away_team"],
            "kickoff_time": api_dados_fixture["kickoff_time"],
            "agreed_score": decision.agreed_score,
            "provider_count": 3,
            "providers": providers,
            "settlement_status": "pending",
            "actual_score": None,
            "decision_reason": decision.reason,
            "publication_status": "published",
        }
        if dry_run:
            would_publish += 1
        elif save_agreement_publication(connection, publication):
            inserted += 1

    # A previously published future fixture that disappeared from the successfully
    # refreshed canonical feed is no longer an active agreement. Keep its history,
    # but append a withdrawal event instead of silently leaving stale advice visible.
    for key, previous in latest.items():
        if key in processed_keys:
            continue
        outcome = _withdraw_previous(
            connection, previous, reason="fixture_missing_from_canonical_feed",
            now=now, dry_run=dry_run,
        )
        withdrawn += int(outcome == "withdrawn")
        would_withdraw += int(outcome == "would_withdraw")

    return {
        "date": match_date,
        "enabled": True,
        "dry_run": dry_run,
        "provider_observation_counts": {
            provider: sum(1 for row in observations if row.get("provider_id") == provider)
            for provider in APPROVED_PROVIDERS
        },
        "observations_stored": stored,
        "agreements_evaluated": evaluated,
        "publishable_agreements": publishable,
        "newly_published": inserted,
        "newly_withdrawn": withdrawn,
        "would_publish_in_dry_run": would_publish if dry_run else None,
        "would_withdraw_in_dry_run": would_withdraw if dry_run else None,
        "withheld_reasons": withheld,
        "provider_errors": provider_errors,
        "message": "Only unanimous, fresh, pre-kickoff exact-score agreements are published.",
    }


def run(*, match_date: str | None = None, days_ahead: int = 7) -> dict[str, Any]:
    if os.getenv("INDEPENDENT_BOARDS_ENABLED", "false").strip().lower() != "true":
        return {"enabled": False, "message": "Independent boards are disabled; no provider calls or writes were made."}
    timezone_name = DEFAULT_TIMEZONE
    zone = ZoneInfo(timezone_name)
    now = datetime.now(timezone.utc)
    if match_date:
        target_dates = [match_date]
    else:
        count = max(1, min(int(days_ahead), 7))
        today = datetime.now(zone).date()
        from datetime import timedelta
        target_dates = [(today + timedelta(days=offset)).isoformat() for offset in range(count)]

    connection = connect()
    try:
        initialize(connection)
        initialize_independent_storage(connection)
        results = [
            collect_and_publish(
                connection, target_date,
                api_dados_key=os.getenv("API_DADOS_RAPIDAPI_KEY"),
                betminer_key=os.getenv("BETMINER_RAPIDAPI_KEY"),
                now=now,
                timezone_name=timezone_name,
                dry_run=os.getenv("INDEPENDENT_BOARDS_DRY_RUN", "false").strip().lower() == "true",
            )
            for target_date in target_dates
        ]
        return {
            "dates_processed": len(results),
            "total_newly_published": sum(int(item.get("newly_published", 0)) for item in results),
            "results": results,
            "note": "The provider look-ahead horizon is limited by each source's documented coverage; unsupported future dates remain empty.",
        }
    finally:
        connection.close()

if __name__ == "__main__":
    print(run())
