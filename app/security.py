import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import AdminSession, AdminUser

password_hasher = PasswordHasher()
_dummy_password_hash = password_hasher.hash(secrets.token_urlsafe(32))
bearer_scheme = HTTPBearer(auto_error=False)
JWT_ISSUER = "gmvpn-admin"
JWT_AUDIENCE = "gmvpn-admin"


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_unknown_user_password(password: str) -> None:
    verify_password(_dummy_password_hash, password)


def require_jwt_secret() -> str:
    secret = (settings.jwt_secret or "").strip()
    if len(secret) < 32 or secret.startswith("CHANGE_ME"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        )
    return secret


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_access_token(admin: AdminUser, session_id: UUID) -> str:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=settings.access_token_ttl_seconds)
    claims = {
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "sub": str(admin.id),
        "sid": str(session_id),
        "typ": "access",
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": secrets.token_urlsafe(12),
    }
    return jwt.encode(claims, require_jwt_secret(), algorithm="HS256")


def get_current_admin(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AdminUser:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired access token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized
    try:
        claims = jwt.decode(
            credentials.credentials,
            require_jwt_secret(),
            algorithms=["HS256"],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["exp", "iat", "sub", "sid", "typ", "iss", "aud"]},
        )
        if claims.get("typ") != "access":
            raise unauthorized
        admin_id = UUID(claims["sub"])
        session_id = UUID(claims["sid"])
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise unauthorized

    now = datetime.now(timezone.utc)
    session = db.get(AdminSession, session_id)
    if (
        session is None
        or session.admin_user_id != admin_id
        or session.revoked_at is not None
        or session.expires_at <= now
    ):
        raise unauthorized
    admin = db.get(AdminUser, admin_id)
    if admin is None or not admin.is_active:
        raise unauthorized
    request.state.admin_session_id = session_id
    return admin
