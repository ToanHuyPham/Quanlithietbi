from enum import Enum

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, check_in


class AuthEventType(str, Enum):
    LOGIN_SUCCESS = "LOGIN_SUCCESS"
    LOGIN_FAILED = "LOGIN_FAILED"
    PASSWORD_CHANGED = "PASSWORD_CHANGED"
    PASSWORD_RESET = "PASSWORD_RESET"
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
    ACCOUNT_UNLOCKED = "ACCOUNT_UNLOCKED"


class AuditLog(Base, TimestampMixin):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_entity_created_id", "entity_type", "entity_id", "created_at", "id"),
        Index("ix_audit_logs_created_id", "created_at", "id"),
        Index("ix_audit_logs_actor_created", "actor_id", "created_at"),
    )

    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True, default=None
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    before_json: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    after_json: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)


class AuthLog(Base, TimestampMixin):
    __tablename__ = "auth_logs"
    __table_args__ = (
        check_in("event_type", AuthEventType, "ck_auth_logs_event_type"),
        Index("ix_auth_logs_username_created", "username", "created_at", "id"),
        Index("ix_auth_logs_created_id", "created_at", "id"),
    )

    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True, default=None
    )
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True, default=None)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
