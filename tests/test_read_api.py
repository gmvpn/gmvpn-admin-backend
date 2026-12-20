from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import AdminSession, AdminUser, AuditLog
from app.security import create_access_token, hash_password


def _admin_token(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "ci-only-read-api-secret-with-more-than-32-characters")
    admin = AdminUser(
        username=f"read_api_{uuid4().hex[:12]}",
        password_hash=hash_password("Read-API-Test-Password-2026!"),
        is_active=True,
    )
    with SessionLocal() as db:
        db.add(admin)
        db.flush()
        session = AdminSession(
            admin_user_id=admin.id,
            refresh_token_hash=uuid4().hex * 2,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(session)
        db.commit()
        token = create_access_token(admin, session.id)
        return token, admin.id, session.id


def test_read_api_requires_admin_and_dashboard_uses_explicit_missing_status(monkeypatch):
    token, admin_id, session_id = _admin_token(monkeypatch)
    try:
        with TestClient(app) as client:
            unauthorized = client.get("/api/v1/dashboard")
            assert unauthorized.status_code == 401

            response = client.get(
                "/api/v1/dashboard",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["mode"] == "read_only"
            assert body["generated_at"]
            assert "sources" in body
            assert "recent_events" in body

            total_configs = next(item for item in body["metrics"] if item["metric"] == "total_configs")
            assert total_configs["value"] is None
            assert total_configs["status"] in {
                "not_implemented",
                "requires_source_change",
                "temporarily_unavailable",
            }
    finally:
        with SessionLocal() as db:
            db.execute(delete(AuditLog).where(AuditLog.actor_id == str(admin_id)))
            db.execute(delete(AdminSession).where(AdminSession.id == session_id))
            db.execute(delete(AdminUser).where(AdminUser.id == admin_id))
            db.commit()


def test_read_api_history_filters_and_read_only_routes(monkeypatch):
    token, admin_id, session_id = _admin_token(monkeypatch)
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {token}"}
            history = client.get(
                "/api/v1/history",
                params={"metric": "not_existing_metric", "interval": "day", "source": "backend"},
                headers=headers,
            )
            assert history.status_code == 200
            assert history.json()["items"] == []
            assert history.json()["status"] == "not_implemented"

            releases = client.get("/api/v1/github/releases", headers=headers)
            assert releases.status_code == 200
            assert releases.json()["status"] == "not_implemented"

            assert client.post("/api/v1/dashboard", headers=headers).status_code == 405
    finally:
        with SessionLocal() as db:
            db.execute(delete(AuditLog).where(AuditLog.actor_id == str(admin_id)))
            db.execute(delete(AdminSession).where(AdminSession.id == session_id))
            db.execute(delete(AdminUser).where(AdminUser.id == admin_id))
            db.commit()
