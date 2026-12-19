
"""Daily public-data ingestion phase used by the autonomous runner.

Run from services/api:
    python -m app.jobs.daily_pipeline

This module only refreshes and stores factual match data. The production daily
orchestrator is app.jobs.run_daily, which subsequently evaluates models,
generates private candidate snapshots, and invokes governed publication.
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging

from app.ingestion.openfootball import (
    SourceSpec,
    default_sources,
    fetch_source,
    parse_source,
    source_checksum,
)
from app.storage import (
    connect,
    count_matches,
    initialize,
    save_source_snapshot,
    upsert_matches,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("football-pipeline")


def run(sources: list[SourceSpec] | None = None) -> dict:
    started_at = datetime.now(timezone.utc).isoformat()

    connection = connect()
    initialize(connection)

    report = {
        "started_at": started_at,
        "sources_ok": 0,
        "sources_failed": 0,
        "matches_seen": 0,
        "matches_upserted": 0,
        "errors": [],
    }

    try:
        source_list = sources if sources is not None else default_sources()

        for spec in source_list:
            try:
                raw = fetch_source(spec.url)
                rows = parse_source(raw, spec)
                checksum = source_checksum(raw)

                upserted = upsert_matches(
                    connection,
                    rows,
                    source_checksum=checksum,
                )

                save_source_snapshot(
                    connection,
                    spec.url,
                    checksum,
                    len(rows),
                )

                report["sources_ok"] += 1
                report["matches_seen"] += len(rows)
                report["matches_upserted"] += upserted

                logger.info(
                    "Ingested %s %s: %s rows",
                    spec.competition,
                    spec.season,
                    len(rows),
                )

            except Exception as exc:
                # One unavailable league must not stop other sources.
                report["sources_failed"] += 1
                report["errors"].append({
                    "url": spec.url,
                    "error": str(exc),
                })

                logger.warning(
                    "Source failed: %s (%s)",
                    spec.url,
                    exc,
                )

                try:
                    save_source_snapshot(
                        connection,
                        spec.url,
                        "",
                        0,
                        status="failed",
                        error=str(exc),
                    )
                except Exception:
                    logger.exception(
                        "Could not record failed source status"
                    )

        report["database_matches"] = count_matches(connection)
        report["finished_at"] = datetime.now(timezone.utc).isoformat()

    finally:
        connection.close()

    logger.info("Pipeline finished: %s", report)
    return report


if __name__ == "__main__":
    result = run()
    print(result)

    if result["sources_ok"] == 0:
        raise SystemExit(
            "No public football data sources could be ingested."
        )
