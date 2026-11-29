from enum import Enum

from sqlalchemy import Boolean, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UTCDateTime, check_in


class NotificationType(str, Enum):
    WARRANTY_EXPIRY = "WARRANTY_EXPIRY"
    HANDOVER_NEW = "HANDOVER_NEW"
    HANDOVER_CONFIRMED = "HANDOVER_CONFIRMED"
    REQUEST_NEW = "REQUEST_NEW"
    REQUEST_STATUS = "REQUEST_STATUS"


class Notification(Base, TimestampMixin):
    __tablename__ = "notifications"
    __table_args__ = (
        check_in("type", NotificationType, "ck_notifications_type"),
        Index(
            "uq_notifications_recipient_dedup",
            "recipient_id",
            "dedup_key",
            unique=True,
            sqlite_where=text("dedup_key IS NOT NULL"),
            postgresql_where=text("dedup_key IS NOT NULL"),
        ),
        Index(
            "ix_notifications_recipient_read_created",
            "recipient_id",
            "is_read",
            "created_at",
        ),
    )

    recipient_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True, default=None)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True, default=None)
    dedup_key: Mapped[str | None] = mapped_column(String(128), nullable=True, default=None)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at: Mapped[object | None] = mapped_column(UTCDateTime(), nullable=True, default=None)
