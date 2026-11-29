from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, create_db_engine, utc_now
from app.core.dependencies import get_db
from app.core.security import hash_password
from app.core.storage import LocalFileStorage
from app.db import base as _all_models  # noqa: F401
from app.main import create_app
from app.modules.devices.models import Category, Device, DeviceModel, StockItem
from app.modules.users.models import User


@pytest.fixture()
def test_db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_it_assets.db"


@pytest.fixture()
def test_engine(test_db_path: Path):
    url = f"sqlite:///{test_db_path}"
    engine = create_db_engine(url)
    Base.metadata.create_all(bind=engine)

    # SQLITE-SPECIFIC: install append-only triggers on audit_logs in test DB
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_update
                BEFORE UPDATE ON audit_logs
                BEGIN
                    SELECT RAISE(ABORT, 'audit_logs is append-only: UPDATE is forbidden');
                END;
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_delete
                BEFORE DELETE ON audit_logs
                BEGIN
                    SELECT RAISE(ABORT, 'audit_logs is append-only: DELETE is forbidden');
                END;
                """
            )
        )

    yield engine
    engine.dispose()


@pytest.fixture()
def test_session_factory(test_engine):
    return sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )


@pytest.fixture()
def seeded_data(test_session_factory) -> dict:
    now = utc_now()
    with test_session_factory() as session:
        admin = User(
            username="admin",
            email="admin@test.local",
            full_name="Admin User",
            password_hash=hash_password("Admin@123456"),
            role="ADMIN",
            is_active=True,
            must_change_password=False,
        )
        alice = User(
            username="alice",
            email="alice@test.local",
            full_name="Alice User",
            password_hash=hash_password("User@123456"),
            role="USER",
            is_active=True,
            must_change_password=False,
        )
        bob = User(
            username="bob",
            email="bob@test.local",
            full_name="Bob User",
            password_hash=hash_password("User@123456"),
            role="USER",
            is_active=True,
            must_change_password=False,
        )
        session.add_all([admin, alice, bob])
        session.flush()

        cat_laptop = Category(name="Laptop", kind="ASSET")
        cat_acc = Category(name="Accessories", kind="CONSUMABLE")
        session.add_all([cat_laptop, cat_acc])
        session.flush()

        model_dell = DeviceModel(
            category_id=cat_laptop.id,
            name="Dell Latitude 5430",
            brand="Dell",
            model_code="DELL-5430",
        )
        model_mouse = DeviceModel(
            category_id=cat_acc.id,
            name="Logitech Mouse",
            brand="Logitech",
            model_code="LOGI-M1",
        )
        session.add_all([model_dell, model_mouse])
        session.flush()

        stock_mouse = StockItem(model_id=model_mouse.id, quantity=3, min_threshold=1)
        dev1 = Device(
            model_id=model_dell.id,
            name="Dell #1",
            asset_tag="TAG-001",
            serial_number="SN-001",
            status="IN_STOCK",
            warranty_expire_at=now + timedelta(days=20),
            purchase_price=20000000,
            supplier="FPT",
        )
        dev2 = Device(
            model_id=model_dell.id,
            name="Dell #2",
            asset_tag="TAG-002",
            serial_number="SN-002",
            status="IN_STOCK",
            warranty_expire_at=now + timedelta(days=80),
            purchase_price=20000000,
            supplier="FPT",
        )
        session.add_all([stock_mouse, dev1, dev2])
        session.commit()

        return {
            "admin_id": admin.id,
            "alice_id": alice.id,
            "bob_id": bob.id,
            "model_dell_id": model_dell.id,
            "model_mouse_id": model_mouse.id,
            "dev1_id": dev1.id,
            "dev2_id": dev2.id,
        }


@pytest.fixture()
def client(test_session_factory, seeded_data, tmp_path: Path, monkeypatch) -> Generator[TestClient, None, None]:
    monkeypatch.setenv("STORAGE_LOCAL_DIR", str(tmp_path / "storage"))
    from app.core.config import get_settings

    get_settings.cache_clear()

    # Ensure LocalFileStorage uses temp dir
    import app.modules.assignments.router as assign_router

    assign_router._service.storage = LocalFileStorage(str(tmp_path / "storage"))

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        db = test_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as c:
        yield c


def login_headers(client: TestClient, username: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


_REPORT_ROWS: list[tuple[str, str, float]] = []


def pytest_runtest_logreport(report) -> None:
    if report.when == "call" or (report.when == "setup" and report.failed):
        _REPORT_ROWS.append((report.nodeid, report.outcome.upper(), report.duration))


def pytest_sessionfinish(session, exitstatus) -> None:
    if not _REPORT_ROWS:
        return
    report_path = Path(__file__).resolve().parent / "last_test_report.md"
    passed = sum(1 for _, out, _ in _REPORT_ROWS if out == "PASSED")
    failed = sum(1 for _, out, _ in _REPORT_ROWS if out != "PASSED")
    total_time = sum(d for _, _, d in _REPORT_ROWS)
    lines = [
        "# Kết quả chạy Auto Test (`pytest`)",
        "",
        f"- **Tổng số:** {len(_REPORT_ROWS)} | **PASSED:** {passed} | **FAILED:** {failed} | **Thời gian:** {total_time:.2f}s",
        "",
        "| # | Test Case | Kết quả | Thời gian (s) |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for idx, (nodeid, outcome, dur) in enumerate(_REPORT_ROWS, start=1):
        lines.append(f"| {idx} | `{nodeid}` | **{outcome}** | {dur:.3f} |")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def pytest_terminal_summary(terminalreporter) -> None:
    report_path = Path(__file__).resolve().parent / "last_test_report.md"
    if report_path.exists():
        terminalreporter.write_sep("-", f"Da xuat bao cao chi tiet tai: {report_path}")


def assert_handover_assignment_invariants(db) -> None:
    """State invariants for devices, assignments, and handover_reports."""
    from sqlalchemy import func, select
    from app.modules.assignments.models import Assignment, HandoverReport
    from app.modules.devices.models import Device

    # 1. Every PENDING_CONFIRM report has an open assignment for to_user_id on the same device
    pending_reports = list(
        db.scalars(select(HandoverReport).where(HandoverReport.status == "PENDING_CONFIRM"))
    )
    for rep in pending_reports:
        asn = db.get(Assignment, rep.new_assignment_id)
        assert asn is not None
        assert asn.returned_at is None
        assert asn.assigned_to_user_id == rep.to_user_id
        assert asn.device_id == rep.device_id

    # 2. Each device has at most 1 open assignment
    dup_rows = db.execute(
        select(Assignment.device_id, func.count(Assignment.id))
        .where(Assignment.device_id.is_not(None), Assignment.returned_at.is_(None))
        .group_by(Assignment.device_id)
        .having(func.count(Assignment.id) > 1)
    ).all()
    assert dup_rows == [], f"Devices with >1 open assignment: {dup_rows}"

    # 3. IN_STOCK has 0 open assignments; ASSIGNED has exactly 1 open assignment
    devices = list(db.scalars(select(Device).where(Device.deleted_at.is_(None))))
    for dev in devices:
        open_cnt = db.scalar(
            select(func.count(Assignment.id)).where(
                Assignment.device_id == dev.id,
                Assignment.returned_at.is_(None),
            )
        )
        if dev.status == "IN_STOCK":
            assert open_cnt == 0, f"IN_STOCK device {dev.id} has open assignment"
        elif dev.status == "ASSIGNED":
            assert open_cnt == 1, f"ASSIGNED device {dev.id} has {open_cnt} open assignments"
