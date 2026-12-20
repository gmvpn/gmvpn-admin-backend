from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import engine

app = FastAPI(
    title="GMVPN Admin API",
    version="0.2.0",
    docs_url="/docs" if settings.app_env == "development" else None,
    redoc_url=None,
)


@app.get("/health/live", tags=["health"])
def liveness() -> dict[str, str]:
    return {"status": "ok", "service": "gmvpn-admin-backend"}


@app.get("/health/ready", tags=["health"])
def readiness() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        # Never expose credentials, hostnames, or driver details in health responses.
        raise HTTPException(status_code=503, detail={"status": "not_ready", "database": "unavailable"})
    return {"status": "ready", "database": "connected"}
