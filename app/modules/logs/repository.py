from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, or_, select, tuple_
from sqlalchemy.orm import Session

from app.modules.logs.models import AuditLog, AuthLog


class LogsRepository:
    def add_audit_log(self, session: Session, log: AuditLog) -> AuditLog:
        session.add(log)
        return log

    def add_auth_log(self, session: Session, log: AuthLog) -> AuthLog:
        session.add(log)
        return log

    def list_audit_logs_cursor(
        self,
        session: Session,
        limit: int,
        cursor_ts: datetime | None = None,
        cursor_id: str | None = None,
        actor_id: str | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[AuditLog]:
        stmt = select(AuditLog)
        conditions = []
        if actor_id:
            conditions.append(AuditLog.actor_id == actor_id)
        if entity_type:
            conditions.append(AuditLog.entity_type == entity_type)
        if entity_id:
            conditions.append(AuditLog.entity_id == entity_id)
        if date_from:
            conditions.append(AuditLog.created_at >= date_from)
        if date_to:
            conditions.append(AuditLog.created_at <= date_to)
        if cursor_ts is not None and cursor_id is not None:
            conditions.append(
                or_(
                    AuditLog.created_at < cursor_ts,
                    and_(AuditLog.created_at == cursor_ts, AuditLog.id < cursor_id),
                )
            )
        if conditions:
            stmt = stmt.where(*conditions)

        stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1)
        return list(session.scalars(stmt).all())

    def list_auth_logs_cursor(
        self,
        session: Session,
        limit: int,
        cursor_ts: datetime | None = None,
        cursor_id: str | None = None,
        username: str | None = None,
        event_type: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[AuthLog]:
        stmt = select(AuthLog)
        conditions = []
        if username:
            conditions.append(AuthLog.username == username)
        if event_type:
            conditions.append(AuthLog.event_type == event_type)
        if date_from:
            conditions.append(AuthLog.created_at >= date_from)
        if date_to:
            conditions.append(AuthLog.created_at <= date_to)
        if cursor_ts is not None and cursor_id is not None:
            conditions.append(
                tuple_(AuthLog.created_at, AuthLog.id) < (cursor_ts, cursor_id)
            )
        if conditions:
            stmt = stmt.where(*conditions)

        stmt = stmt.order_by(AuthLog.created_at.desc(), AuthLog.id.desc()).limit(limit + 1)
        return list(session.scalars(stmt).all())
