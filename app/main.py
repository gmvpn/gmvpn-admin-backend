from fastapi import FastAPI
from app.config import settings

app = FastAPI(
    title="GMVPN Admin API",
    version="0.1.0",
    docs_url="/docs" if settings.app_env == "development" else None,
    redoc_url=None,
)


@app.get("/health/live", tags=["health"])
def liveness() -> dict[str, str]:
    return {"status": "ok", "service": "gmvpn-admin-backend"}


@app.get("/health/ready", tags=["health"])
def readiness() -> dict[str, str]:
    # Database connectivity check will be added with the first migration.
    return {"status": "starting", "database": "not_checked"}
