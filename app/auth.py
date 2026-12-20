import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import AdminSession, AdminUser, AuditLog, LoginAttempt
from app.security import (
    create_access_token,
    get_current_admin,
    hash_token,
    verify_password,
    verify_unknown_user_password,
    require_jwt_secret,
)

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=1024)


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: str = Field(min_length=32, max_length=256)


def _login_key_hash(peer: str, username: str) -> str:
    material = f"{peer}:{username.strip().casefold()}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _record_login_attempt(db: Session, key_hash: str) -> int:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=settings.login_rate_limit_window_seconds)
    reset_window = LoginAttempt.window_started_at < cutoff
    statement = (
        pg_insert(LoginAttempt)
        .values(key_hash=key_hash, window_started_at=now, attempt_count=1)
        .on_conflict_do_update(
            index_elements=[LoginAttempt.key_hash],
            set_={
                "attempt_count": case(
                    (reset_window, 1),
                    else_=LoginAttempt.attempt_count + 1,
                ),
                "window_started_at": case(
                    (reset_window, now),
                    else_=LoginAttempt.window_started_at,
                ),
            },
        )
        .returning(LoginAttempt.attempt_count)
    )
    count = db.execute(statement).scalar_one()
    db.commit()
    return int(count)


def _token_response(admin: AdminUser, session_id, refresh_token: str) -> dict:
    return {
        "access_token": create_access_token(admin, session_id),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_ttl_seconds,
    }


@router.post("/login")
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    require_jwt_secret()
    peer = request.client.host if request.client else "unknown"
    key_hash = _login_key_hash(peer, payload.username)
    attempts = _record_login_attempt(db, key_hash)
    if attempts > settings.login_rate_limit_attempts:
        db.add(AuditLog(actor_type="anonymous", actor_id=payload.username.strip()[:160], action="auth.login", outcome="rate_limited", details_json={"peer_hash": key_hash}))
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts; try again later",
            headers={"Retry-After": str(settings.login_rate_limit_window_seconds)},
        )

    admin = db.scalar(select(AdminUser).where(AdminUser.username == payload.username.strip()))
    if admin is None:
        verify_unknown_user_password(payload.password)
        valid_login = False
    else:
        password_valid = verify_password(admin.password_hash, payload.password)
        valid_login = admin.is_active and password_valid

    if not valid_login or admin is None:
        db.add(AuditLog(actor_type="anonymous", actor_id=payload.username.strip()[:160], action="auth.login", outcome="failure", details_json={"peer_hash": key_hash}))
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    db.execute(delete(LoginAttempt).where(LoginAttempt.key_hash == key_hash))
    refresh_token = secrets.token_urlsafe(48)
    now = datetime.now(timezone.utc)
    session = AdminSession(
        id=uuid4(),
        admin_user_id=admin.id,
        refresh_token_hash=hash_token(refresh_token),
        expires_at=now + timedelta(seconds=settings.refresh_token_ttl_seconds),
    )
    admin.last_login_at = now
    db.add(session)
    db.add(AuditLog(actor_type="admin", actor_id=str(admin.id), action="auth.login", outcome="success", details_json={"session_id": str(session.id)}))
    db.commit()
    return _token_response(admin, session.id, refresh_token)


@router.post("/refresh")
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> dict:
    require_jwt_secret()
    now = datetime.now(timezone.utc)
    session = db.scalar(
        select(AdminSession).where(
            AdminSession.refresh_token_hash == hash_token(payload.refresh_token)
        ).with_for_update()
    )
    if (
        session is None
        or session.revoked_at is not None
        or session.expires_at <= now
    ):
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    admin = db.get(AdminUser, session.admin_user_id)
    if admin is None or not admin.is_active:
        session.revoked_at = now
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    rotated_refresh_token = secrets.token_urlsafe(48)
    session.refresh_token_hash = hash_token(rotated_refresh_token)
    session.last_used_at = now
    db.commit()
    return _token_response(admin, session.id, rotated_refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    admin: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> None:
    session_id = request.state.admin_session_id
    session = db.get(AdminSession, session_id)
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(timezone.utc)
        db.add(AuditLog(actor_type="admin", actor_id=str(admin.id), action="auth.logout", outcome="success", details_json={"session_id": str(session.id)}))
        db.commit()
    return None


@router.get("/me")
def me(admin: AdminUser = Depends(get_current_admin)) -> dict:
    return {"id": str(admin.id), "username": admin.username, "is_active": admin.is_active}
