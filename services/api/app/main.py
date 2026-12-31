from datetime import date, datetime, timezone
from collections import defaultdict
import os
import sqlite3
import time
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
    list_published_forecasts_for_match_date, publication_status,
)
from app.time_utils import forecast_calendar_date


class Settings(BaseSettings):
    # A Cloud Run service with no explicit setting must not expose internals.
    app_env: str = "production" if os.getenv("K_SERVICE") else "development"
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


CACHE_SECONDS = 300
_cache: dict[tuple, tuple[float, dict]] = {}


def _cached(key: tuple, build):
    """Serve repeat public requests from memory so traffic cannot drain quota."""
    if not production:
        return build()
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = build()
    if len(_cache) >= 256:
        _cache.clear()
    _cache[key] = (now, value)
    return value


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
    return _board(forecast_calendar_date(), "today")


def _board(match_date: str, label: str):
    def build():
        connection = connect()
        try:
            initialize(connection)
            items = list_published_forecasts_for_match_date(connection, match_date=match_date)
            return {
                "date": match_date,
                "items": items,
                "published": bool(items),
                "message": None if items else f"No forecasts have passed all publication checks for {label}.",
            }
        finally:
            connection.close()

    return _cached(("board", match_date, label), build)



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

    return _board(match_date, "this match date")


@app.get("/api/v1/public/status")
def public_status():
    """Return a deliberately limited status summary for the public website."""
    return _cached(("status",), _public_status)


def _public_status():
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
                "primary_feed": any(
                    "football-data.org" in str(source.get("source_url")) for source in sources
                ),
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
