from fastapi import FastAPI, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import engine
from app.auth import router as auth_router
from app.ingestion import router as ingestion_router
from app.read_api import router as read_api_router

app = FastAPI(
    title="GMVPN Admin API",
    version="0.3.0",
    docs_url="/docs" if settings.app_env == "development" else None,
    redoc_url=None,
)

app.include_router(auth_router)
app.include_router(ingestion_router)
app.include_router(read_api_router)


@app.get("/health/live", tags=["health"])
def liveness() -> dict[str, str]:
    return {"status": "ok", "service": "gmvpn-admin-backend"}


@app.get("/health/ready", tags=["health"])
def readiness() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected"}
    except SQLAlchemyError:
        # Never return the database URL, driver error, host, or credentials.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "database": "unavailable"},
        )
