from datetime import datetime, timezone
from collections import defaultdict
import sqlite3
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict
from app.data_quality import audit_match_data, unique_completed_history
from app.storage import (
    connect, initialize, source_health, latest_model_evaluation, load_matches,
    latest_forecast_performance,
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
    return response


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
    # Candidate snapshots are never exposed as official forecasts.
    return {
        "date": datetime.now(timezone.utc).date().isoformat(),
        "items": [],
        "published": False,
        "message": "No model has passed the publishing gate; candidate forecasts remain unpublished.",
    }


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
        today = datetime.now(timezone.utc).date().isoformat()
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
            "publishing_enabled": False,
        }
    finally:
        connection.close()


@app.get("/api/v1/system/model-status")
def model_status():
    """Publicly expose the latest evaluation; no result means no model is promoted."""
    connection = connect()
    try:
        initialize(connection)
        latest = latest_model_evaluation(connection)
        if latest is None:
            return {
                "evaluated": False,
                "promoted_model": None,
                "publishing_enabled": False,
                "message": "No model evaluation has been recorded yet.",
            }
        return {
            "evaluated": True,
            "evaluated_at": latest["evaluated_at"],
            "completed_matches": latest["match_count"],
            "report": latest["report"],
            "governance": latest["governance"],
            "promoted_model": latest["governance"].get("promoted_model"),
            "publishing_enabled": False,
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
                "publishing_enabled": False,
            }
        return {
            **latest["report"],
            "snapshot_generated_at": latest["generated_at"],
            "publishing_enabled": False,
        }
    finally:
        connection.close()
