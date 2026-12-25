from datetime import date, datetime, timezone
from collections import defaultdict
import sqlite3
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict
from app.data_quality import audit_match_data, unique_completed_history
from app.storage import (
    connect, initialize, source_health, latest_model_evaluation, load_matches,
    latest_forecast_performance,
)
from app.publication import (
    list_published_forecasts, list_published_forecasts_for_match_date, publication_status,
)
from app.time_utils import forecast_calendar_date
from app.independent_storage import (
    initialize_independent_storage,
    list_agreement_publications,
    list_high_confidence_snapshots,
    list_independent_settlements,
)


class Settings(BaseSettings):
    app_env: str = "development"
    cors_origins: str = "http://localhost:5173"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
production = settings.app_env.casefold() == "production"
app = FastAPI(
    title="Football Prediction Engine API",
    version="0.1.0",
    docs_url=None if production else "/docs",
    redoc_url=None if production else "/redoc",
    openapi_url=None if production else "/openapi.json",
)
PUBLIC_PRODUCTION_PATHS = {
    "/health",
    "/api/v1/forecasts/today",
    "/api/v1/forecasts/by-date",
    "/api/v1/public/status",
    "/api/v1/independent/agreement/by-date",
    "/api/v1/independent/high-confidence/by-date",
}


@app.middleware("http")
async def production_public_route_guard(request, call_next):
    """Expose only explicitly approved read-only routes on the public service."""
    if production:
        if request.method not in {"GET", "HEAD"}:
            return JSONResponse(
                status_code=405,
                content={"detail": "Method not allowed."},
                headers={"Allow": "GET, HEAD"},
            )
        if request.url.path not in PUBLIC_PRODUCTION_PATHS:
            return JSONResponse(
                status_code=404,
                content={"detail": "Not found."},
            )
    return await call_next(request)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault(
        "Referrer-Policy",
        "strict-origin-when-cross-origin",
    )
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()",
    )
    if production:
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000",
        )
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip().rstrip("/")
        for origin in settings.cors_origins.split(",")
        if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["Content-Type"],
    max_age=600,
)


@app.get("/health")
def health():
    """Liveness endpoint; it does not depend on external storage."""
    return {"status": "ok", "environment": settings.app_env}


def _check_storage_readiness(connection) -> str:
    """Verify that the configured storage backend accepts a lightweight read."""
    if isinstance(connection, sqlite3.Connection):
        connection.execute("SELECT 1").fetchone()
        return "sqlite"

    next(
        connection.collection("source_snapshots").limit(1).stream(),
        None,
    )
    return "firestore"


@app.get("/ready")
def readiness():
    """Readiness endpoint; returns 503 when the configured storage is unavailable."""
    connection = None
    try:
        connection = connect()
        initialize(connection)
        backend = _check_storage_readiness(connection)
        return {
            "status": "ready",
            "storage_backend": backend,
            "checks": {"storage_read": "ok"},
        }
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Configured storage backend is unavailable.",
        ) from exc
    finally:
        if connection is not None:
            connection.close()


@app.get("/api/v1/forecasts/today")
def todays_forecasts():
    """Return only immutable, governance-approved public forecast records."""
    today = forecast_calendar_date()
    connection = connect()
    try:
        initialize(connection)
        items = list_published_forecasts(connection, forecast_date=today)
        return {
            "date": today,
            "items": items,
            "published": bool(items),
            "message": None if items else "No forecasts have passed all publication checks for today.",
        }
    finally:
        connection.close()



@app.get("/api/v1/forecasts/by-date")
def forecasts_by_match_date(match_date: str):
    """Return immutable, governed public forecasts for one fixture calendar date."""
    try:
        parsed_date = date.fromisoformat(match_date)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="match_date must be an ISO calendar date (YYYY-MM-DD).",
        ) from exc
    if parsed_date.isoformat() != match_date:
        raise HTTPException(
            status_code=422,
            detail="match_date must use YYYY-MM-DD format.",
        )

    connection = connect()
    try:
        initialize(connection)
        items = list_published_forecasts_for_match_date(
            connection, match_date=match_date, limit=500
        )
        return {
            "date": match_date,
            "items": items,
            "published": bool(items),
            "message": None if items else "No forecasts have passed all publication checks for this match date.",
        }
    finally:
        connection.close()


def _validated_match_date(match_date: str) -> str:
    try:
        parsed_date = date.fromisoformat(match_date)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="match_date must be an ISO calendar date (YYYY-MM-DD).") from exc
    if parsed_date.isoformat() != match_date:
        raise HTTPException(status_code=422, detail="match_date must use YYYY-MM-DD format.")
    return match_date


@app.get("/api/v1/independent/agreement/by-date")
def independent_agreement_by_date(match_date: str):
    """Return only immutable three-provider unanimous exact-score publications."""
    target_date = _validated_match_date(match_date)
    connection = connect()
    try:
        initialize(connection)
        initialize_independent_storage(connection)
        all_versions = list_agreement_publications(connection, target_date)
        latest_by_fixture = {}
        for item in all_versions:
            key = str(item.get("fixture_key") or "")
            if key and (key not in latest_by_fixture or int(item.get("version", 0)) > int(latest_by_fixture[key].get("version", 0))):
                latest_by_fixture[key] = item
        settlements = list_independent_settlements(connection, target_date, "agreement")
        latest_settlement = {}
        for settlement in settlements:
            key = settlement.get("snapshot_id")
            if key and (key not in latest_settlement or int(settlement.get("version", 0)) > int(latest_settlement[key].get("version", 0))):
                latest_settlement[key] = settlement
        # A withdrawal is an append-only event: hide it from the active board while
        # retaining the previous publication and its eventual settlement for audit.
        items = [
            item for item in latest_by_fixture.values()
            if item.get("publication_status", "published") != "withdrawn"
        ]
        public_items = []
        for item in items:
            result = latest_settlement.get(item.get("publication_id"))
            providers = [
                {
                    "provider_id": provider.get("provider_id"),
                    "predicted_score": provider.get("predicted_score"),
                    "attribution_url": provider.get("attribution_url"),
                }
                for provider in item.get("providers", [])
            ]
            public_items.append({
                "publication_id": item.get("publication_id"),
                "version": item.get("version"),
                "match_date": item.get("match_date"),
                "competition": item.get("competition"),
                "home_team": item.get("home_team"),
                "away_team": item.get("away_team"),
                "kickoff_time": item.get("kickoff_time"),
                "agreed_score": item.get("agreed_score"),
                "provider_count": item.get("provider_count"),
                "providers": providers,
                "published_at": item.get("published_at"),
                "settlement_status": ("correct" if result.get("is_correct") else "incorrect") if result else "pending",
                "actual_score": result.get("actual_score") if result else None,
            })
        public_items.sort(key=lambda item: (item.get("kickoff_time", ""), item.get("competition", ""), item.get("home_team", "")))
        return {
            "date": target_date,
            "items": public_items,
            "published": bool(items),
            "message": None if items else "No three-provider exact-score agreements have been published for this date.",
        }
    finally:
        connection.close()


@app.get("/api/v1/independent/high-confidence/by-date")
def independent_high_confidence_by_date(match_date: str):
    """Return only immutable internal high-confidence selections for one fixture date."""
    target_date = _validated_match_date(match_date)
    connection = connect()
    try:
        initialize(connection)
        initialize_independent_storage(connection)
        all_snapshots = list_high_confidence_snapshots(connection, target_date)
        latest_by_match = {}
        for item in all_snapshots:
            key = str(item.get("match_id") or "")
            if key and (key not in latest_by_match or str(item.get("created_at", "")) > str(latest_by_match[key].get("created_at", ""))):
                latest_by_match[key] = item
        items = list(latest_by_match.values())
        settlements = list_independent_settlements(connection, target_date, "high_confidence")
        latest_settlement = {}
        for settlement in settlements:
            key = settlement.get("snapshot_id")
            if key and (key not in latest_settlement or int(settlement.get("version", 0)) > int(latest_settlement[key].get("version", 0))):
                latest_settlement[key] = settlement
        public_items = []
        for item in items:
            result = latest_settlement.get(item.get("snapshot_id"))
            public_items.append({
                "snapshot_id": item.get("snapshot_id"),
                "model_version": item.get("model_version"),
                "match_date": item.get("match_date"),
                "competition": item.get("competition"),
                "home_team": item.get("home_team"),
                "away_team": item.get("away_team"),
                "kickoff_time": item.get("kickoff_time"),
                "selection": item.get("selection"),
                "probability": item.get("probability"),
                "agreeing_models": item.get("agreeing_models"),
                "published_at": item.get("created_at"),
                "settlement_status": ("correct" if result.get("is_correct") else "incorrect") if result else "pending",
                "actual_score": result.get("actual_score") if result else None,
            })
        public_items.sort(key=lambda item: (item.get("kickoff_time", ""), item.get("competition", ""), item.get("home_team", "")))
        return {
            "date": target_date,
            "items": public_items,
            "published": bool(items),
            "message": None if items else "No internal predictions have passed the high-confidence calibration gates for this date.",
        }
    finally:
        connection.close()


@app.get("/api/v1/public/status")
def public_status():
    """Return a deliberately limited status summary for the public website."""
    connection = connect()
    try:
        initialize(connection)
        sources = source_health(connection)
        latest_model = latest_model_evaluation(connection)
        latest_performance = latest_forecast_performance(connection)
        today_publication = publication_status(
            connection, forecast_date=forecast_calendar_date()
        )

        if latest_model is None:
            public_model_status = {
                "evaluated": False,
                "completed_matches": 0,
                "promoted_model": None,
            }
        else:
            governance = latest_model["governance"]
            public_model_status = {
                "evaluated": True,
                "completed_matches": latest_model["match_count"],
                "promoted_model": governance.get("promoted_model"),
            }

        if latest_performance is None:
            public_performance = {
                "evaluated": False,
                "reason": "No settled forecasts have been evaluated yet.",
                "settled_forecast_count": 0,
                "matched_fixture_count_all_families": 0,
                "matched_sample": {"evaluated_forecast_count": 0, "models": {}},
                "sample_size_warning": "Performance cannot be assessed until forecasts settle.",
            }
        else:
            report = latest_performance["report"]
            matched_sample = report.get("matched_sample")
            settled_forecast_count = report.get("settled_forecast_count", 0)
            matched_forecast_count = (
                matched_sample.get("evaluated_forecast_count", 0)
                if isinstance(matched_sample, dict) else 0
            )
            public_performance = {
                "evaluated": bool(
                    report.get("evaluated", False)
                    or settled_forecast_count
                    or matched_forecast_count
                ),
                "reason": report.get("reason"),
                "settled_forecast_count": settled_forecast_count,
                "matched_fixture_count_all_families": report.get(
                    "matched_fixture_count_all_families", 0
                ),
                "matched_sample": {
                    "evaluated_forecast_count": matched_sample.get(
                        "evaluated_forecast_count", 0
                    ),
                    "models": matched_sample.get("models", {}),
                } if isinstance(matched_sample, dict) else None,
                "sample_size_warning": report.get("sample_size_warning"),
            }

        return {
            "dataHealth": {
                "source_count": len(sources),
                "fresh_source_count": sum(
                    1 for source in sources if source["fresh"]
                ),
            },
            "modelStatus": public_model_status,
            "performance": public_performance,
            "publication": today_publication,
        }
    finally:
        connection.close()


@app.get("/api/v1/system/data-health")
def data_health():
    """Public operational transparency for source freshness and ingestion health."""
    connection = connect()
    try:
        initialize(connection)
        sources = source_health(connection)
        return {
            "source_count": len(sources),
            "fresh_source_count": sum(1 for source in sources if source["fresh"]),
            "sources": sources,
            "note": "Freshness does not guarantee complete fixture coverage or live scores.",
        }
    finally:
        connection.close()


@app.get("/api/v1/system/data-quality")
def data_quality():
    """Report factual-data coverage and exclusions used by the prediction engine."""
    connection = connect()
    try:
        initialize(connection)
        matches = load_matches(connection)
        today = forecast_calendar_date()
        audit = audit_match_data(matches, forecast_date=today)
        clean_history = unique_completed_history(matches)

        teams_by_competition = defaultdict(set)
        for row in clean_history:
            competition = row.get("competition") or "unknown"
            teams_by_competition[competition].add(row.get("home_team"))
            teams_by_competition[competition].add(row.get("away_team"))

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "database_records": len(matches),
            "usable_unique_completed_matches": len(clean_history),
            "excluded_completed_records": max(
                0, audit["completed_records"] - len(clean_history)
            ),
            "teams_with_usable_history_by_competition": {
                competition: len(teams - {None, ""})
                for competition, teams in sorted(teams_by_competition.items())
            },
            "audit": audit,
            "interpretation": {
                "duplicate_groups": "Repeated records for the same competition, date and teams; exact repeats are collapsed.",
                "conflicting_result_groups": "Fixtures with incompatible final scores or a mixture of scheduled and completed records; excluded from training and forecast selection.",
                "coverage_warning": "A valid record count does not prove that every competition, team or season is complete.",
            },
        }
    finally:
        connection.close()


@app.get("/api/v1/system/model-status")
def model_status():
    """Expose the latest evaluation to development-only callers."""
    connection = connect()
    try:
        initialize(connection)
        latest = latest_model_evaluation(connection)
        if latest is None:
            return {
                "evaluated": False,
                "promoted_model": None,
                    "message": "No model evaluation has been recorded yet.",
            }
        return {
            "evaluated": True,
            "evaluated_at": latest["evaluated_at"],
            "completed_matches": latest["match_count"],
            "report": latest["report"],
            "governance": latest["governance"],
            "promoted_model": latest["governance"].get("promoted_model"),
        }
    finally:
        connection.close()


@app.get("/api/v1/system/forecast-performance")
def forecast_performance():
    """Descriptive results for settled archived forecasts; not a model promotion."""
    connection = connect()
    try:
        initialize(connection)
        latest = latest_forecast_performance(connection)
        if latest is None:
            return {
                "evaluated": False,
                "reason": "No scheduled forecast-performance snapshot has been recorded yet.",
                }
        return {
            **latest["report"],
            "snapshot_generated_at": latest["generated_at"],
        }
    finally:
        connection.close()
