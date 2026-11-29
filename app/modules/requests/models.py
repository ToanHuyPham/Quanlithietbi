from enum import Enum

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, SoftDeleteMixin, TimestampMixin, UTCDateTime, check_in


class RequestStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PARTIALLY_FULFILLED = "PARTIALLY_FULFILLED"
    FULFILLED = "FULFILLED"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"


class Request(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "requests"
    __table_args__ = (
        check_in("status", RequestStatus, "ck_requests_status"),
        Index("ix_requests_status_created", "status", "created_at"),
        Index("ix_requests_requester_created", "requester_id", "created_at"),
    )

    requester_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True, default=None
    )
    reviewed_at: Mapped[object | None] = mapped_column(UTCDateTime(), nullable=True, default=None)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class RequestItem(Base, TimestampMixin):
    __tablename__ = "request_items"
    __table_args__ = (
        CheckConstraint("quantity_requested >= 1", name="ck_request_items_qty_req_positive"),
        CheckConstraint("quantity_fulfilled >= 0", name="ck_request_items_qty_ful_non_negative"),
        CheckConstraint(
            "quantity_fulfilled <= quantity_requested",
            name="ck_request_items_qty_ful_lte_req",
        ),
        Index("ix_request_items_request_id", "request_id"),
    )

    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("requests.id", ondelete="CASCADE"), nullable=False
    )
    model_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("device_models.id"), nullable=False
    )
    quantity_requested: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_fulfilled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
