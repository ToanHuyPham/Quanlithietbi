from enum import Enum

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UTCDateTime, check_in


class HandoverReportType(str, Enum):
    TRANSFER = "TRANSFER"
    LOAN = "LOAN"


class HandoverStatus(str, Enum):
    PENDING_CONFIRM = "PENDING_CONFIRM"
    CONFIRMED = "CONFIRMED"
    DISPUTED = "DISPUTED"


class Assignment(Base, TimestampMixin):
    __tablename__ = "assignments"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="ck_assignments_quantity_positive"),
        Index(
            "uq_assignments_active_device",
            "device_id",
            unique=True,
            sqlite_where=text("device_id IS NOT NULL AND returned_at IS NULL"),
            postgresql_where=text("device_id IS NOT NULL AND returned_at IS NULL"),
        ),
        Index("ix_assignments_user_returned", "assigned_to_user_id", "returned_at"),
        Index("ix_assignments_device_assigned", "device_id", "assigned_at"),
    )

    device_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("devices.id"), nullable=True, default=None
    )
    model_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("device_models.id"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    assigned_to_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    assigned_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    request_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("requests.id"), nullable=True, default=None
    )
    assigned_at: Mapped[object] = mapped_column(UTCDateTime(), nullable=False)
    returned_at: Mapped[object | None] = mapped_column(UTCDateTime(), nullable=True, default=None)
    note: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)


class HandoverReport(Base, TimestampMixin):
    __tablename__ = "handover_reports"
    __table_args__ = (
        check_in("report_type", HandoverReportType, "ck_handover_reports_type"),
        check_in("status", HandoverStatus, "ck_handover_reports_status"),
        Index(
            "uq_handover_one_pending_per_device",
            "device_id",
            unique=True,
            # SQLITE-SPECIFIC
            sqlite_where=text("status = 'PENDING_CONFIRM'"),
            postgresql_where=text("status = 'PENDING_CONFIRM'"),
        ),
        Index("ix_handover_reports_status", "status"),
        Index("ix_handover_reports_users", "from_user_id", "to_user_id"),
    )

    device_id: Mapped[str] = mapped_column(String(36), ForeignKey("devices.id"), nullable=False)
    from_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    to_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    closed_assignment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assignments.id"), nullable=False
    )
    new_assignment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assignments.id"), nullable=False
    )
    report_type: Mapped[str] = mapped_column(String(16), nullable=False, default="TRANSFER")
    due_at: Mapped[object | None] = mapped_column(UTCDateTime(), nullable=True, default=None)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_CONFIRM")
    confirmed_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True, default=None
    )
    confirmed_at: Mapped[object | None] = mapped_column(UTCDateTime(), nullable=True, default=None)
    note: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)


class Attachment(Base, TimestampMixin):
    __tablename__ = "attachments"
    __table_args__ = (
        CheckConstraint("file_size > 0", name="ck_attachments_file_size_positive"),
        Index("ix_attachments_handover_report_id", "handover_report_id"),
    )

    handover_report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handover_reports.id", ondelete="CASCADE"), nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
