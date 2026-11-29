from __future__ import annotations

import hashlib
import secrets
import string
from datetime import timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import get_settings
from app.core.database import utc_now
from app.core.exceptions import AppException, ErrorCode

_ph = PasswordHasher()

# Used for constant-time verification when username does not exist (prevents timing enumeration)
DUMMY_PASSWORD_HASH = _ph.hash("dummy-constant-time-password-value")


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def generate_temp_password(length: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def create_access_token(user_id: str, username: str, role: str, token_version: int) -> str:
    settings = get_settings()
    now = utc_now()
    exp = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: dict[str, Any] = {
        "sub": user_id,
        "username": username,
        "role": role,
        "tv": token_version,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        if payload.get("type") != "access":
            raise AppException(401, ErrorCode.UNAUTHORIZED, "Invalid token type")
        return payload
    except jwt.ExpiredSignatureError as exc:
        raise AppException(401, ErrorCode.TOKEN_EXPIRED, "Access token expired") from exc
    except jwt.PyJWTError as exc:
        raise AppException(401, ErrorCode.UNAUTHORIZED, "Invalid access token") from exc


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
