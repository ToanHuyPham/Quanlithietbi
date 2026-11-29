from __future__ import annotations

from typing import Generator

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, utc_now
from app.core.exceptions import AppException, ErrorCode
from app.core.security import decode_access_token
from app.modules.users.models import User

bearer_scheme = HTTPBearer(auto_error=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise AppException(401, ErrorCode.UNAUTHORIZED, "Missing authentication credentials")

    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    token_version = payload.get("tv")
    if not user_id:
        raise AppException(401, ErrorCode.UNAUTHORIZED, "Invalid token payload")

    user = db.scalar(select(User).where(User.id == user_id, User.deleted_at.is_(None)))
    if user is None:
        raise AppException(401, ErrorCode.UNAUTHORIZED, "User not found")
    if not user.is_active:
        raise AppException(401, ErrorCode.ACCOUNT_INACTIVE, "Account is deactivated")
    if user.locked_until and user.locked_until > utc_now():
        raise AppException(401, ErrorCode.ACCOUNT_LOCKED, "Account is temporarily locked")
    if user.token_version != token_version:
        raise AppException(401, ErrorCode.TOKEN_REVOKED, "Token has been revoked")

    return user


def require_verified_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.must_change_password:
        raise AppException(
            403,
            ErrorCode.PASSWORD_CHANGE_REQUIRED,
            "You must change your password before accessing this resource",
        )
    return current_user


def require_admin(current_user: User = Depends(require_verified_user)) -> User:
    if current_user.role != "ADMIN":
        raise AppException(403, ErrorCode.FORBIDDEN, "Administrator privileges required")
    return current_user
