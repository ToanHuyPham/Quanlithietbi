from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, UTCDateTime


class RefreshToken(Base, TimestampMixin):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("ix_refresh_tokens_user_id", "user_id"),
    )

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    expires_at: Mapped[object] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[object | None] = mapped_column(UTCDateTime(), nullable=True, default=None)


class LoginAttempt(Base, TimestampMixin):
    __tablename__ = "login_attempts"

    key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[object] = mapped_column(UTCDateTime(), nullable=False)
    locked_until: Mapped[object | None] = mapped_column(UTCDateTime(), nullable=True, default=None)
