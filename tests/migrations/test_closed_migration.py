from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from app.core.config import get_settings
from app.db.base import Base
from app.modules.assignments.models import HandoverReportType, HandoverStatus
from app.modules.devices.models import CategoryKind, DeviceStatus, StockMovementType
from app.modules.logs.models import AuthEventType
from app.modules.notifications.models import NotificationType
from app.modules.requests.models import RequestStatus
from app.modules.users.models import UserRole


def _upgrade_temp_db(tmp_path: Path, monkeypatch, filename: str = "mig.db") -> tuple[Path, str, Config]:
    db_file = tmp_path / filename
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    return db_file, db_url, cfg


def test_upgrade_downgrade_upgrade(tmp_path: Path, monkeypatch):
    db_file, _db_url, cfg = _upgrade_temp_db(tmp_path, monkeypatch, "roundtrip.db")

    try:
        conn = sqlite3.connect(db_file)
        try:
            ts = "2026-01-01T00:00:00+00:00"
            conn.execute(
                """
                INSERT INTO users (id, username, email, full_name, password_hash, role, is_active,
                                   must_change_password, token_version, version, created_at, updated_at)
                VALUES
                  ('u1', 'mig_u1', 'u1@example.com', 'User 1', 'hash', 'USER', 1, 0, 1, 1, ?, ?),
                  ('u2', 'mig_u2', 'u2@example.com', 'User 2', 'hash', 'ADMIN', 1, 0, 1, 1, ?, ?)
                """,
                (ts, ts, ts, ts),
            )
            conn.execute(
                "INSERT INTO categories (id, name, kind, created_at, updated_at) VALUES ('c1', 'Laptop', 'ASSET', ?, ?)",
                (ts, ts),
            )
            conn.execute(
                "INSERT INTO device_models (id, category_id, name, brand, model_code, created_at, updated_at) VALUES ('m1', 'c1', 'Dell', 'Dell', 'DELL-1', ?, ?)",
                (ts, ts),
            )
            conn.execute(
                """
                INSERT INTO devices (id, model_id, name, asset_tag, serial_number, status, version, created_at, updated_at)
                VALUES ('d1', 'm1', 'Dell XPS', 'TAG-M1', 'SN-M1', 'ASSIGNED', 1, ?, ?)
                """,
                (ts, ts),
            )
            conn.execute(
                """
                INSERT INTO assignments (id, device_id, model_id, quantity, assigned_to_user_id, assigned_by_user_id, assigned_at, created_at, updated_at)
                VALUES ('a1', 'd1', 'm1', 1, 'u1', 'u2', ?, ?, ?)
                """,
                (ts, ts, ts),
            )
            conn.execute(
                """
                INSERT INTO handover_reports (id, device_id, from_user_id, to_user_id, closed_assignment_id, new_assignment_id, report_type, status, created_at, updated_at)
                VALUES ('h1', 'd1', 'u1', 'u2', 'a1', 'a1', 'TRANSFER', 'PENDING_CONFIRM', ?, ?)
                """,
                (ts, ts),
            )
            for idx, st in enumerate([m.value for m in RequestStatus], start=1):
                conn.execute(
                    """
                    INSERT INTO requests (id, requester_id, status, reason, version, created_at, updated_at)
                    VALUES (?, 'u1', ?, ?, 1, ?, ?)
                    """,
                    (f"r{idx}", st, f"Reason {st}", ts, ts),
                )
            conn.execute(
                """
                INSERT INTO audit_logs (id, actor_id, action, entity_type, entity_id, created_at, updated_at)
                VALUES ('al1', 'u2', 'SEED', 'system', 'sys', ?, ?)
                """,
                (ts, ts),
            )
            conn.commit()
        finally:
            conn.close()

        # Downgrade 1 step (-1: f6a7b8c9d0e1 -> e5f6a7b8c9d0), then 1 more step to d4e5f6a7b8c9 (CLOSED -> FULFILLED)
        command.downgrade(cfg, "-1")
        command.downgrade(cfg, "d4e5f6a7b8c9")

        conn = sqlite3.connect(db_file)
        try:
            closed_idx = [m.value for m in RequestStatus].index("CLOSED") + 1
            row = conn.execute("SELECT status FROM requests WHERE id = ?", (f"r{closed_idx}",)).fetchone()
            assert row is not None and row[0] == "FULFILLED"
        finally:
            conn.close()

        # Upgrade back to head
        command.upgrade(cfg, "head")
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize(
    ("table", "column", "enum_cls"),
    [
        ("users", "role", UserRole),
        ("categories", "kind", CategoryKind),
        ("devices", "status", DeviceStatus),
        ("stock_movements", "movement_type", StockMovementType),
        ("requests", "status", RequestStatus),
        ("handover_reports", "report_type", HandoverReportType),
        ("handover_reports", "status", HandoverStatus),
        ("notifications", "type", NotificationType),
        ("auth_logs", "event_type", AuthEventType),
    ],
)
def test_check_matches_enum(tmp_path: Path, monkeypatch, table: str, column: str, enum_cls):
    db_file, _db_url, _cfg = _upgrade_temp_db(tmp_path, monkeypatch, f"chk_{table}_{column}.db")
    try:
        conn = sqlite3.connect(db_file)
        try:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            assert row is not None, f"Table {table} not found"
            ddl = row[0]
            pattern = rf"CHECK\s*\(\s*{column}\s+IN\s*\(([^)]+)\)\s*\)"
            m = re.search(pattern, ddl, flags=re.IGNORECASE)
            assert m is not None, f"CHECK ({column} IN (...)) not found in DDL for {table}: {ddl}"
            db_values = set(re.findall(r"'([^']+)'", m.group(1)))
            enum_values = {member.value for member in enum_cls}
            assert db_values == enum_values
        finally:
            conn.close()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_schema_matches_models(tmp_path: Path, monkeypatch):
    _db_file, db_url, _cfg = _upgrade_temp_db(tmp_path, monkeypatch, "compare.db")
    try:
        engine = create_engine(db_url)
        try:
            with engine.connect() as conn:
                mc = MigrationContext.configure(conn, opts={"compare_type": True})
                diffs = compare_metadata(mc, Base.metadata)
                assert diffs == [], f"Schema drift detected: {diffs}"
        finally:
            engine.dispose()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_critical_objects_exist(tmp_path: Path, monkeypatch):
    db_file, _db_url, _cfg = _upgrade_temp_db(tmp_path, monkeypatch, "critical.db")
    try:
        conn = sqlite3.connect(db_file)
        try:
            indexes = {
                row[0]: row[1]
                for row in conn.execute(
                    "SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
                ).fetchall()
            }
            assert "uq_assignments_active_device" in indexes
            assert "returned_at IS NULL" in indexes["uq_assignments_active_device"]
            assert "uq_handover_one_pending_per_device" in indexes
            assert "PENDING_CONFIRM" in indexes["uq_handover_one_pending_per_device"]
            assert "uq_users_username_active" in indexes
            assert "deleted_at IS NULL" in indexes["uq_users_username_active"]
            assert "uq_users_email_active" in indexes
            assert "deleted_at IS NULL" in indexes["uq_users_email_active"]

            # Triggers blocking UPDATE/DELETE on audit_logs
            ts = "2026-01-01T00:00:00+00:00"
            conn.execute(
                "INSERT INTO audit_logs (id, action, entity_type, entity_id, created_at, updated_at) VALUES ('t1', 'X', 't', '1', ?, ?)",
                (ts, ts),
            )
            conn.commit()
            with pytest.raises(sqlite3.DatabaseError):
                conn.execute("UPDATE audit_logs SET action='Y' WHERE id='t1'")
            with pytest.raises(sqlite3.DatabaseError):
                conn.execute("DELETE FROM audit_logs WHERE id='t1'")

            # Critical CHECK constraints on stock_items and request_items
            stock_ddl = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='stock_items'"
            ).fetchone()[0]
            assert "quantity >= 0" in stock_ddl
            req_items_ddl = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='request_items'"
            ).fetchone()[0]
            assert "quantity_fulfilled <= quantity_requested" in req_items_ddl
        finally:
            conn.close()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
