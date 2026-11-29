from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.middleware import get_request_id
from app.core.pagination import decode_cursor, encode_cursor
from app.core.responses import CursorMeta
from app.modules.logs.models import AuditLog, AuthLog
from app.modules.logs.repository import LogsRepository
from app.modules.logs.schemas import AuditLogOut, AuthLogOut


class LogsService:
    def __init__(self, repo: LogsRepository | None = None) -> None:
        self.repo = repo or LogsRepository()

    def record_audit(
        self,
        session: Session,
        *,
        actor_id: str | None,
        action: str,
        entity_type: str,
        entity_id: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> AuditLog:
        log = AuditLog(
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before_json=json.dumps(before, default=str) if before is not None else None,
            after_json=json.dumps(after, default=str) if after is not None else None,
            request_id=get_request_id(),
        )
        return self.repo.add_audit_log(session, log)

    def record_auth(
        self,
        session: Session,
        *,
        user_id: str | None,
        username: str,
        event_type: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
        reason: str | None = None,
    ) -> AuthLog:
        log = AuthLog(
            user_id=user_id,
            username=username,
            event_type=event_type,
            ip_address=ip_address,
            user_agent=user_agent[:512] if user_agent else None,
            reason=reason,
        )
        return self.repo.add_auth_log(session, log)

    def get_audit_logs(
        self,
        session: Session,
        *,
        limit: int = 50,
        cursor: str | None = None,
        actor_id: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> tuple[list[AuditLogOut], CursorMeta]:
        cursor_ts, cursor_id = decode_cursor(cursor) if cursor else (None, None)
        rows = self.repo.list_audit_logs_cursor(
            session,
            limit=limit,
            cursor_ts=cursor_ts,
            cursor_id=cursor_id,
            actor_id=actor_id,
            entity_type=entity_type,
            entity_id=entity_id,
            date_from=date_from,
            date_to=date_to,
        )
        has_more = len(rows) > limit
        items = rows[:limit]
        next_cursor = encode_cursor(items[-1].created_at, items[-1].id) if has_more and items else None
        return (
            [AuditLogOut.model_validate(item) for item in items],
            CursorMeta(next_cursor=next_cursor, has_more=has_more, limit=limit),
        )

    def get_auth_logs(
        self,
        session: Session,
        *,
        limit: int = 50,
        cursor: str | None = None,
        username: str | None = None,
        event_type: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> tuple[list[AuthLogOut], CursorMeta]:
        cursor_ts, cursor_id = decode_cursor(cursor) if cursor else (None, None)
        rows = self.repo.list_auth_logs_cursor(
            session,
            limit=limit,
            cursor_ts=cursor_ts,
            cursor_id=cursor_id,
            username=username,
            event_type=event_type,
            date_from=date_from,
            date_to=date_to,
        )
        has_more = len(rows) > limit
        items = rows[:limit]
        next_cursor = encode_cursor(items[-1].created_at, items[-1].id) if has_more and items else None
        return (
            [AuthLogOut.model_validate(item) for item in items],
            CursorMeta(next_cursor=next_cursor, has_more=has_more, limit=limit),
        )
