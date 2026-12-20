from datetime import datetime, timedelta, timezone
from uuid import uuid4
import secrets

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth import _login_key_hash
from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import (
    AdminSession,
    AdminUser,
    ApiCredential,
    AuditLog,
    IngestionEvent,
    LoginAttempt,
)
from app.security import hash_password, hash_token


def test_health_endpoints_with_postgresql():
    with TestClient(app) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")

    assert live.status_code == 200
    assert live.json()["status"] == "ok"
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "database": "connected"}


def test_admin_login_refresh_rotation_and_logout(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "ci-only-secret-value-with-more-than-32-characters")
    username = f"ci_{uuid4().hex[:16]}"
    password = "CI-Only-Strong-Password-2026!"
    admin = AdminUser(username=username, password_hash=hash_password(password), is_active=True)

    with SessionLocal() as db:
        db.add(admin)
        db.commit()
        admin_id = admin.id

    try:
        with TestClient(app) as client:
            login = client.post(
                "/api/v1/auth/login",
                json={"username": username, "password": password},
            )
            assert login.status_code == 200
            tokens = login.json()
            assert tokens["token_type"] == "bearer"

            me = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
            assert me.status_code == 200
            assert me.json()["username"] == username

            refresh = client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": tokens["refresh_token"]},
            )
            assert refresh.status_code == 200
            rotated = refresh.json()
            assert rotated["refresh_token"] != tokens["refresh_token"]

            old_refresh = client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": tokens["refresh_token"]},
            )
            assert old_refresh.status_code == 401

            new_me = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {rotated['access_token']}"},
            )
            assert new_me.status_code == 200

            logout = client.post(
                "/api/v1/auth/logout",
                headers={"Authorization": f"Bearer {rotated['access_token']}"},
            )
            assert logout.status_code == 204

            revoked_me = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {rotated['access_token']}"},
            )
            assert revoked_me.status_code == 401
    finally:
        with SessionLocal() as db:
            db.execute(delete(AuditLog).where(AuditLog.actor_id == str(admin_id)))
            db.execute(delete(AdminSession).where(AdminSession.admin_user_id == admin_id))
            db.execute(delete(AdminUser).where(AdminUser.id == admin_id))
            db.execute(
                delete(LoginAttempt).where(
                    LoginAttempt.key_hash == _login_key_hash("testclient", username)
                )
            )
            db.commit()


def test_ingestion_is_idempotent_and_rejects_personal_identifiers():
    source_instance = f"probe-ci-{uuid4().hex}"
    prefix = "gmad_" + secrets.token_hex(6)
    token = prefix + "." + secrets.token_urlsafe(32)
    credential = ApiCredential(
        name="ci-probe-test",
        credential_type="device",
        token_prefix=prefix,
        token_hash=hash_token(token),
        source="probe",
        source_instance_id=source_instance,
        scopes=["ingest:events"],
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    )

    with SessionLocal() as db:
        db.add(credential)
        db.commit()
        credential_id = credential.id

    now = datetime.now(timezone.utc).isoformat()
    event_id = str(uuid4())
    batch = {
        "batch_id": str(uuid4()),
        "source": "probe",
        "events": [
            {
                "event_id": event_id,
                "schema_version": 1,
                "source": "probe",
                "source_instance_id": source_instance,
                "event_type": "PROBE_BATCH_COMPLETED",
                "occurred_at": now,
                "sent_at": now,
                "sequence_number": 1,
                "payload": {"processed_count": 1, "download_speed_kbps": 42},
                "metadata": {"app_version": "ci", "platform": "android"},
            }
        ],
    }

    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {token}"}
            first = client.post("/api/v1/ingest/events", json=batch, headers=headers)
            assert first.status_code == 200
            assert first.json()["accepted"] == 1
            assert first.json()["duplicates"] == 0

            duplicate = client.post("/api/v1/ingest/events", json=batch, headers=headers)
            assert duplicate.status_code == 200
            assert duplicate.json()["accepted"] == 0
            assert duplicate.json()["duplicates"] == 1

            private_payload = {
                **batch,
                "batch_id": str(uuid4()),
                "events": [
                    {
                        **batch["events"][0],
                        "event_id": str(uuid4()),
                        "sequence_number": 2,
                        "payload": {"phone_number": "+10000000000"},
                    }
                ],
            }
            rejected = client.post(
                "/api/v1/ingest/events",
                json=private_payload,
                headers=headers,
            )
            assert rejected.status_code == 200
            assert rejected.json()["accepted"] == 0
            assert rejected.json()["rejected"] == 1

        with SessionLocal() as db:
            stored = db.scalar(
                select(func.count())
                .select_from(IngestionEvent)
                .where(
                    IngestionEvent.source_instance_id == source_instance,
                    IngestionEvent.event_id == event_id,
                )
            )
            assert stored == 1
    finally:
        with SessionLocal() as db:
            db.execute(
                delete(IngestionEvent).where(
                    IngestionEvent.source_instance_id == source_instance
                )
            )
            db.execute(delete(ApiCredential).where(ApiCredential.id == credential_id))
            db.commit()
