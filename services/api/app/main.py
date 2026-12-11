from datetime import datetime, timezone
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict
from app.storage import connect, initialize, source_health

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
    # Deliberately empty until validated data ingestion and a real model are connected.
    return {"date": datetime.now(timezone.utc).date().isoformat(), "items": [], "published": False}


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
