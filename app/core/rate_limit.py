from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import begin_immediate, run_with_sqlite_retry, utc_now
from app.core.exceptions import AppException, ErrorCode
from app.modules.auth.models import LoginAttempt


class RateLimiterBackend(ABC):
    @abstractmethod
    def check_allowed(self, session: Session, keys: list[str]) -> None:
        """Raises 429 RATE_LIMITED if any key is currently blocked or over limit."""

    @abstractmethod
    def record_failure(self, session: Session, keys: list[str]) -> datetime | None:
        """Records a failed login attempt and returns locked_until if exponential lockout triggered."""

    @abstractmethod
    def reset(self, session: Session, keys: list[str]) -> None:
        """Clears failure counters on successful login."""


class DBLoginRateLimiter(RateLimiterBackend):
    def check_allowed(self, session: Session, keys: list[str]) -> None:
        settings = get_settings()
        now = utc_now()
        rows = session.scalars(select(LoginAttempt).where(LoginAttempt.key.in_(keys))).all()
        for row in rows:
            if row.locked_until and row.locked_until > now:
                retry_after = int((row.locked_until - now).total_seconds()) + 1
                raise AppException(
                    429,
                    ErrorCode.RATE_LIMITED,
                    "Too many login attempts. Please try again later.",
                    details={"retry_after_seconds": retry_after},
                    headers={"Retry-After": str(retry_after)},
                )
            window_end = row.window_started_at + timedelta(minutes=1)
            if window_end > now and row.failed_count >= settings.LOGIN_RATE_LIMIT_PER_MINUTE:
                retry_after = int((window_end - now).total_seconds()) + 1
                raise AppException(
                    429,
                    ErrorCode.RATE_LIMITED,
                    "Too many login attempts. Please try again later.",
                    details={"retry_after_seconds": retry_after},
                    headers={"Retry-After": str(retry_after)},
                )

    def record_failure(self, session: Session, keys: list[str]) -> datetime | None:
        settings = get_settings()
        now = utc_now()
        max_locked_until: datetime | None = None

        def _tx() -> datetime | None:
            nonlocal max_locked_until
            max_locked_until = None
            with begin_immediate(session):
                for key in keys:
                    row = session.scalar(select(LoginAttempt).where(LoginAttempt.key == key))
                    if row is None:
                        row = LoginAttempt(
                            key=key,
                            failed_count=1,
                            window_started_at=now,
                            locked_until=None,
                        )
                        session.add(row)
                    else:
                        if row.window_started_at + timedelta(minutes=15) <= now:
                            row.failed_count = 1
                            row.window_started_at = now
                            row.locked_until = None
                        else:
                            row.failed_count += 1

                    if row.failed_count >= settings.LOGIN_LOCKOUT_THRESHOLD:
                        exponent = row.failed_count - settings.LOGIN_LOCKOUT_THRESHOLD
                        lock_seconds = min(
                            settings.LOGIN_LOCKOUT_BASE_SECONDS * (2**exponent),
                            3600,
                        )
                        row.locked_until = now + timedelta(seconds=lock_seconds)
                        if max_locked_until is None or row.locked_until > max_locked_until:
                            max_locked_until = row.locked_until
            return max_locked_until

        return run_with_sqlite_retry(_tx)

    def reset(self, session: Session, keys: list[str]) -> None:
        def _tx() -> None:
            with begin_immediate(session):
                rows = session.scalars(select(LoginAttempt).where(LoginAttempt.key.in_(keys))).all()
                for row in rows:
                    row.failed_count = 0
                    row.locked_until = None
                    row.window_started_at = utc_now()

        run_with_sqlite_retry(_tx)


def get_rate_limiter() -> RateLimiterBackend:
    return DBLoginRateLimiter()
