"""seed_demo runs as a real subprocess on a real SQLite file (alembic upgrade head included).

A subprocess is used because SessionLocal and the scheduler jobs bind to the global engine at
import time; pointing DATABASE_URL at a temp file in a fresh interpreter is the only way to
exercise the script exactly like `python -m app.db.seed_demo --reset`.
"""
from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Generator

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import create_db_engine, override_utc_now, utc_now
from app.modules.assignments.models import Assignment, Attachment, HandoverReport
from app.modules.devices.models import Device, DeviceModel, StockItem, StockMovement
from app.modules.logs.models import AuditLog, AuthLog
from app.modules.notifications.models import Notification
from app.modules.requests.models import Request
from app.modules.users.models import User
from tests.conftest import assert_handover_assignment_invariants

ROOT = Path(__file__).resolve().parents[2]


def _run_seed(workdir: Path, *args: str, app_env: str = "development") -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{(workdir / 'demo.db').as_posix()}",
        "STORAGE_LOCAL_DIR": str(workdir / "storage"),
        "APP_ENV": app_env,
        "PYTHONIOENCODING": "utf-8",
    }
    return subprocess.run(
        [sys.executable, "-m", "app.db.seed_demo", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


@contextmanager
def _session(workdir: Path) -> Generator[Session, None, None]:
    """Opens the seeded DB and disposes the engine afterwards (Windows keeps the file locked otherwise)."""
    engine = create_db_engine(f"sqlite:///{(workdir / 'demo.db').as_posix()}")
    try:
        with sessionmaker(bind=engine, expire_on_commit=False)() as db:
            yield db
    finally:
        engine.dispose()


def _fingerprint(db: Session) -> dict[str, object]:
    """Everything that must be identical between two `--reset` runs (ids/uuids excluded)."""
    users = {u.id: u.username for u in db.scalars(select(User))}
    holders = {
        a.device_id: users[a.assigned_to_user_id]
        for a in db.scalars(select(Assignment).where(Assignment.returned_at.is_(None), Assignment.device_id.is_not(None)))
    }
    devices = sorted(
        (d.asset_tag, d.serial_number, d.status, holders.get(d.id)) for d in db.scalars(select(Device))
    )
    requests = sorted(
        (users[r.requester_id], r.status, r.reason) for r in db.scalars(select(Request))
    )
    tags = {d.id: d.asset_tag for d in db.scalars(select(Device))}
    handovers = sorted(
        (tags[h.device_id], users[h.from_user_id], users[h.to_user_id], h.report_type, h.status)
        for h in db.scalars(select(HandoverReport))
    )
    moves = [
        (m.movement_type, m.quantity_delta, m.quantity_after)
        for m in db.scalars(select(StockMovement).order_by(StockMovement.created_at))
    ]
    return {
        "devices": devices,
        "requests": requests,
        "handovers": handovers,
        "moves": moves,
        "auth_events": sorted(Counter(db.scalars(select(AuthLog.event_type))).items()),
        "audit_actions": sorted(Counter(db.scalars(select(AuditLog.action))).items()),
        "notification_types": sorted(Counter(db.scalars(select(Notification.type))).items()),
    }


@pytest.fixture(scope="module")
def seeded_demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    workdir = tmp_path_factory.mktemp("seed_demo")
    result = _run_seed(workdir, "--reset")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Tài khoản demo" in result.stdout
    return workdir


def test_override_utc_now_ticks_and_restores() -> None:
    start = datetime(2026, 11, 20, 2, 0, tzinfo=timezone.utc)
    with override_utc_now(start):
        first, second = utc_now(), utc_now()
        assert first == start
        assert second == start + timedelta(milliseconds=1)
    assert abs(utc_now() - datetime.now(timezone.utc)) < timedelta(seconds=5)


def test_seed_demo_data_is_consistent(seeded_demo: Path) -> None:
    with _session(seeded_demo) as db:
        assert_handover_assignment_invariants(db)

        # No negative stock, every device has at most 1 open assignment
        assert db.scalar(select(func.min(StockItem.quantity))) >= 0
        assert db.scalar(select(func.min(StockMovement.quantity_after))) >= 0
        open_counts = db.execute(
            select(Assignment.device_id, func.count(Assignment.id))
            .where(Assignment.device_id.is_not(None), Assignment.returned_at.is_(None))
            .group_by(Assignment.device_id)
        ).all()
        assert all(cnt == 1 for _, cnt in open_counts)

        # Accounts
        users = {u.username: u for u in db.scalars(select(User))}
        assert len(users) == 11
        regular = ["alice", "bob", "charlie", "dung", "em.hoang", "phuong", "giang", "hung"]
        assert all(users[n].is_active and not users[n].must_change_password for n in regular)
        assert len({users[n].department for n in regular}) == len(regular)
        assert users["newbie"].must_change_password is True
        assert users["tuan"].is_active is False

        # Devices: 30 assets, every status present, warranty buckets
        devices = list(db.scalars(select(Device)))
        assert len(devices) == 30
        assert Counter(d.status for d in devices) == {
            "ASSIGNED": 14, "IN_STOCK": 11, "REPAIRING": 2, "LOST": 1, "RETIRED": 2,
        }
        assert all(d.location for d in devices)
        now = datetime.now(timezone.utc)
        left = [(d.warranty_expire_at - now).days for d in devices]
        assert sum(1 for x in left if 0 <= x < 7) == 2
        assert sum(1 for x in left if 7 <= x < 30) == 3
        assert sum(1 for x in left if 30 <= x < 90) == 3
        assert sum(1 for x in left if x < 0) == 1
        assert sum(1 for x in left if x > 365) == 21

        # Stock
        stock = {
            name: qty
            for name, qty in db.execute(
                select(DeviceModel.name, StockItem.quantity).join(StockItem, StockItem.model_id == DeviceModel.id)
            )
        }
        assert stock == {"Chuột Logitech M331": 3, "Bàn phím Logitech K120": 12, "Cáp HDMI 2m": 40}
        move_types = Counter(db.scalars(select(StockMovement.movement_type)))
        assert move_types["IMPORT"] >= 3 and move_types["FULFILL"] >= 1
        assert move_types["RETURN"] == 3  # regression: return_consumable used to crash

        # Requests
        assert Counter(db.scalars(select(Request.status))) == {
            "PENDING": 20, "APPROVED": 1, "PARTIALLY_FULFILLED": 1, "FULFILLED": 1,
            "REJECTED": 1, "CLOSED": 1, "CANCELLED": 1,
        }
        pending_requesters = {
            r.requester_id for r in db.scalars(select(Request).where(Request.status == "PENDING"))
        }
        assert len(pending_requesters) >= 5
        rejected = db.scalar(select(Request).where(Request.status == "REJECTED"))
        assert rejected is not None and rejected.reject_reason

        # Handovers
        reports = list(db.scalars(select(HandoverReport)))
        assert Counter((r.report_type, r.status) for r in reports) == {
            ("TRANSFER", "CONFIRMED"): 2,
            ("TRANSFER", "PENDING_CONFIRM"): 1,
            ("TRANSFER", "DISPUTED"): 1,
            ("LOAN", "CONFIRMED"): 2,
        }
        loans_due = sorted(r.due_at > now for r in reports if r.report_type == "LOAN")
        assert loans_due == [False, True]  # one overdue, one upcoming

        # Logs & notifications
        auth_events = Counter(db.scalars(select(AuthLog.event_type)))
        for event in ("LOGIN_SUCCESS", "LOGIN_FAILED", "PASSWORD_CHANGED", "ACCOUNT_LOCKED", "ACCOUNT_UNLOCKED"):
            assert auth_events[event] > 0, event
        assert len(set(db.scalars(select(AuthLog.ip_address).where(AuthLog.event_type == "LOGIN_FAILED")))) >= 3
        assert db.scalar(select(func.max(AuditLog.created_at))) < now
        assert db.scalar(select(func.min(AuditLog.created_at))) < now - timedelta(days=60)

        admin_unread = Counter(
            db.scalars(
                select(Notification.type).where(
                    Notification.recipient_id == users["admin"].id, Notification.is_read.is_(False)
                )
            )
        )
        assert admin_unread["WARRANTY_EXPIRY"] > 0
        assert admin_unread["HANDOVER_NEW"] > 0
        assert admin_unread["REQUEST_NEW"] > 0
        user_unread_status = db.scalar(
            select(func.count(Notification.id)).where(
                Notification.recipient_id != users["admin"].id,
                Notification.type == "REQUEST_STATUS",
                Notification.is_read.is_(False),
            )
        )
        assert user_unread_status > 0
        assert db.scalar(select(func.count(Notification.id)).where(Notification.is_read.is_(True))) > 0


def test_seed_demo_traceability_chain_with_attachments(seeded_demo: Path) -> None:
    with _session(seeded_demo) as db:
        users = {u.id: u.username for u in db.scalars(select(User))}
        device = db.scalar(select(Device).where(Device.asset_tag == "IT-ACER-01"))
        assert device is not None
        chain = list(
            db.scalars(select(Assignment).where(Assignment.device_id == device.id).order_by(Assignment.assigned_at))
        )
        assert [(users[a.assigned_by_user_id], users[a.assigned_to_user_id]) for a in chain] == [
            ("admin", "alice"), ("alice", "bob"), ("bob", "charlie"),
        ]
        today = datetime.now(timezone(timedelta(hours=7))).date()
        days_ago = [(today - a.assigned_at.astimezone(timezone(timedelta(hours=7))).date()).days for a in chain]
        assert days_ago == [9, 7, 4]
        assert chain[-1].returned_at is None

        reports = list(db.scalars(select(HandoverReport).where(HandoverReport.device_id == device.id)))
        assert len(reports) == 2 and all(r.status == "CONFIRMED" for r in reports)

        storage = seeded_demo / "storage"
        attachments = list(db.scalars(select(Attachment)))
        assert len(attachments) == 6
        for att in attachments:
            data = (storage / att.storage_path).read_bytes()
            assert len(data) == att.file_size
            assert data.startswith(b"\x89PNG") or data.startswith(b"%PDF-")


def test_seed_demo_refuses_non_empty_db(seeded_demo: Path) -> None:
    result = _run_seed(seeded_demo)
    assert result.returncode == 2
    assert "--reset" in result.stderr


def test_seed_demo_refuses_production(tmp_path: Path) -> None:
    result = _run_seed(tmp_path, "--reset", app_env="production")
    assert result.returncode == 2
    assert "production" in result.stderr
    assert not (tmp_path / "demo.db").exists()


def test_seed_demo_reset_is_reproducible(seeded_demo: Path) -> None:
    with _session(seeded_demo) as db:
        before = _fingerprint(db)

    result = _run_seed(seeded_demo, "--reset")
    assert result.returncode == 0, result.stdout + result.stderr
    with _session(seeded_demo) as db:
        after = _fingerprint(db)
    assert before == after
