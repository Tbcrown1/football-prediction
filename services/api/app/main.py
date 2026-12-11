from datetime import datetime, timezone
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict
from app.forecast_archive import initialize_archive, settled_forecast_performance
from app.storage import connect, initialize, source_health, latest_model_evaluation


class Settings(BaseSettings):
    app_env: str = "development"
    cors_origins: str = "http://localhost:5173"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
app = FastAPI(title="Football Prediction Engine API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "environment": settings.app_env}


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
        initialize_archive(connection)
        return settled_forecast_performance(connection)
    finally:
        connection.close()
