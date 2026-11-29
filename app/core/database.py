from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable, Generator, TypeVar

from sqlalchemy import CheckConstraint, DateTime, MetaData, String, create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.types import TypeDecorator

from app.core.config import get_settings

T = TypeVar("T")


class _ClockOverride:
    """Mutable fake clock: each read advances by `tick` so events keep a deterministic order."""

    def __init__(self, start: datetime, tick: timedelta) -> None:
        self.current = start
        self.tick = tick

    def read(self) -> datetime:
        value = self.current
        self.current = value + self.tick
        return value


_clock_override: ContextVar[_ClockOverride | None] = ContextVar("_clock_override", default=None)


def utc_now() -> datetime:
    """Single source of "now" for the whole app (services, jobs, column defaults)."""
    override = _clock_override.get()
    if override is not None:
        return override.read()
    return datetime.now(timezone.utc)


@contextmanager
def override_utc_now(
    at: datetime, tick: timedelta = timedelta(milliseconds=1)
) -> Generator[None, None, None]:
    """Temporarily makes utc_now() start at `at` (advancing by `tick` per call).

    Intended for seeding/demo data and tests only. Scoped to the current context
    (thread / async task), so concurrent requests keep using the real clock.
    """
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    token = _clock_override.set(_ClockOverride(at.astimezone(timezone.utc), tick))
    try:
        yield
    finally:
        _clock_override.reset(token)


def new_uuid() -> str:
    return str(uuid.uuid4())


class UTCDateTime(TypeDecorator):
    """Stores UTC timestamps as fixed-width ISO-8601 TEXT in SQLite (lexicographically sortable)
    and native TIMESTAMPTZ in PostgreSQL.
    """

    impl = String(32)
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(DateTime(timezone=True))
        return dialect.type_descriptor(String(32))

    def process_bind_param(self, value: datetime | str | None, dialect: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        else:
            value = value.astimezone(timezone.utc)
        if dialect.name == "postgresql":
            return value
        return value.strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")

    def process_result_value(self, value: Any, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)


NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def check_in(column: str, enum_cls: type[Enum], name: str) -> CheckConstraint:
    """Generate a SQL CHECK (col IN (...)) constraint from a Python Enum."""
    values = ", ".join(f"'{member.value}'" for member in enum_cls)
    return CheckConstraint(f"{column} IN ({values})", name=name)


class TimestampMixin:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )


class SoftDeleteMixin:
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, default=None)


def is_sqlite_url(url: str) -> bool:
    return url.startswith("sqlite")


def create_db_engine(database_url: str | None = None):
    url = database_url or get_settings().DATABASE_URL
    connect_args: dict[str, Any] = {}
    if is_sqlite_url(url):
        # SQLITE-SPECIFIC: allow multi-threaded FastAPI/pytest access; lock contention handled by WAL + busy_timeout
        connect_args = {"check_same_thread": False, "timeout": 5.0}

    engine = create_engine(url, connect_args=connect_args, future=True)

    if is_sqlite_url(url):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            # SQLITE-SPECIFIC: required PRAGMAs for FK enforcement, WAL concurrency, and busy handling
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=5000;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.close()

    return engine


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _is_sqlite_busy(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    if isinstance(orig, sqlite3.OperationalError):
        msg = str(orig).lower()
        return "locked" in msg or "busy" in msg
    return "locked" in str(exc).lower() or "busy" in str(exc).lower()


@contextmanager
def begin_immediate(session: Session) -> Generator[Session, None, None]:
    """Acquires SQLite RESERVED write lock immediately at transaction start to avoid mid-tx SQLITE_BUSY.
    Falls back to standard transaction on PostgreSQL.
    """
    if session.in_transaction():
        session.commit()

    dialect_name = session.bind.dialect.name if session.bind is not None else "sqlite"
    if dialect_name == "sqlite":
        # SQLITE-SPECIFIC: BEGIN IMMEDIATE acquires write lock upfront before reading state
        session.execute(text("BEGIN IMMEDIATE"))
    else:
        session.begin()

    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise


def run_with_sqlite_retry(
    fn: Callable[[], T],
    max_retries: int = 5,
    base_delay: float = 0.02,
) -> T:
    """Retries short write transactions when SQLITE_BUSY / database is locked occurs."""
    attempt = 0
    while True:
        try:
            return fn()
        except OperationalError as exc:
            if not _is_sqlite_busy(exc) or attempt >= max_retries:
                raise
            attempt += 1
            time.sleep(base_delay * (2 ** (attempt - 1)))
