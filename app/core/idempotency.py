from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.exceptions import AppException, ErrorCode
from app.core.idempotency_model import IdempotencyKey


def compute_request_hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_idempotent_response(
    session: Session,
    user_id: str,
    method: str,
    path: str,
    key: str | None,
    request_hash: str,
) -> tuple[int, dict[str, Any]] | None:
    if not key:
        return None
    record = session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.method == method,
            IdempotencyKey.path == path,
            IdempotencyKey.key == key,
        )
    )
    if record is None:
        return None
    if record.expires_at <= utc_now():
        session.delete(record)
        session.flush()
        return None
    if record.request_hash != request_hash:
        raise AppException(
            409,
            ErrorCode.IDEMPOTENCY_CONFLICT,
            "Idempotency-Key was already used with a different request payload",
        )
    return record.response_status, json.loads(record.response_body_json)


def save_idempotent_response(
    session: Session,
    user_id: str,
    method: str,
    path: str,
    key: str | None,
    request_hash: str,
    status_code: int,
    response_body: dict[str, Any],
    ttl_hours: int = 24,
) -> None:
    if not key:
        return
    record = IdempotencyKey(
        key=key,
        user_id=user_id,
        method=method,
        path=path,
        request_hash=request_hash,
        response_status=status_code,
        response_body_json=json.dumps(response_body, default=str),
        expires_at=utc_now() + timedelta(hours=ttl_hours),
    )
    session.add(record)
