"""Demo data generator for the frontend.

    python -m app.db.seed_demo           # only runs on an empty database
    python -m app.db.seed_demo --reset   # delete DB + handover files, alembic upgrade head, seed

Every business row is produced by the real services (users, devices, assignments,
handovers, requests, auth), so audit_logs / auth_logs / notifications / stock_movements
are generated naturally. History is placed in the past by running each step inside
`override_utc_now(...)`; all dates are relative to the moment the script runs.
"""
from __future__ import annotations

import argparse
import random
import shutil
import struct
import sys
import zlib
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Generator, TypeVar

from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, begin_immediate, override_utc_now, utc_now
from app.core.exceptions import AppException
from app.core.security import hash_password
from app.db import base as _all_models  # noqa: F401  (registers every model)
from app.jobs.maintenance_jobs import check_overdue_loans, check_pending_handovers_too_long
from app.jobs.warranty_job import check_expiring_warranties
from app.modules.assignments.models import Assignment, Attachment, HandoverReport
from app.modules.assignments.schemas import AssignmentCreate, AssignmentReturnRequest, HandoverConfirmRequest
from app.modules.assignments.service import AssignmentsService
from app.modules.auth.schemas import ChangePasswordRequest, LoginRequest
from app.modules.auth.service import AuthService
from app.modules.devices.models import Device, StockItem, StockMovement
from app.modules.devices.schemas import (
    CategoryCreate,
    DeviceCreate,
    DeviceModelCreate,
    DeviceStatusUpdate,
    StockAdjustRequest,
)
from app.modules.devices.service import DevicesService
from app.modules.logs.models import AuditLog, AuthLog
from app.modules.notifications.models import Notification
from app.modules.notifications.service import NotificationsService
from app.modules.requests.models import Request
from app.modules.requests.schemas import RequestCreate, RequestFulfill, RequestItemCreate, RequestReject
from app.modules.requests.service import RequestsService
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate
from app.modules.users.service import UsersService

T = TypeVar("T")

ROOT_DIR = Path(__file__).resolve().parents[2]
VN_TZ = timezone(timedelta(hours=7))
RANDOM_SEED = 2026

ADMIN_PASSWORD = "Admin@123456"
USER_PASSWORD = "User@123456"
WELCOME_PASSWORD = "Welcome@2026"  # temp password admin gives; users change it on first login
NEWBIE_PASSWORD = "Newbie@123456"

UA_CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
UA_SAFARI = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 Version/18.1 Safari/605.1.15"
UA_SCRIPT = "python-requests/2.32.3"
UA_CURL = "curl/8.5.0"


class SeedRefused(RuntimeError):
    """Raised when the guard rails refuse to seed (production / non-empty DB)."""


# --------------------------------------------------------------------------- #
# Static demo content
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class UserSpec:
    username: str
    full_name: str
    department: str
    phone: str
    date_of_birth: date
    joined_at: date


USERS: list[UserSpec] = [
    UserSpec("alice", "Nguyễn Thị An", "Phát triển phần mềm", "0901000002", date(1996, 8, 20), date(2023, 6, 10)),
    UserSpec("bob", "Trần Văn Bình", "Quản lý sản phẩm", "0901000003", date(1995, 11, 5), date(2022, 9, 15)),
    UserSpec("charlie", "Lê Minh Châu", "Thiết kế UI/UX", "0901000004", date(1998, 2, 12), date(2024, 1, 8)),
    UserSpec("dung", "Phạm Tiến Dũng", "Kế toán", "0901000005", date(1990, 4, 3), date(2019, 3, 18)),
    UserSpec("em.hoang", "Hoàng Thu Em", "Nhân sự", "0901000006", date(1997, 7, 27), date(2023, 2, 1)),
    UserSpec("phuong", "Vũ Thanh Phương", "Kinh doanh", "0901000007", date(1994, 1, 30), date(2021, 11, 22)),
    UserSpec("giang", "Đỗ Hà Giang", "Marketing", "0901000008", date(1999, 10, 9), date(2024, 5, 6)),
    UserSpec("hung", "Bùi Quốc Hùng", "Vận hành", "0901000009", date(1993, 12, 14), date(2020, 8, 3)),
]
LOCKED_USER = UserSpec("tuan", "Phan Anh Tuấn", "Kinh doanh", "0901000010", date(1992, 6, 21), date(2022, 4, 11))
NEWBIE_USER = UserSpec("newbie", "Ngô Gia Bảo", "Phát triển phần mềm", "0901000011", date(2002, 3, 2), date(2026, 11, 24))

# key, category, name, brand, model_code, specs_json, min_threshold (consumables only)
MODELS: list[tuple[str, str, str, str, str, str, int]] = [
    ("ACER", "Laptop", "Acer Nitro 5", "Acer", "ACER-NITRO-5", '{"cpu": "i5-12500H", "ram": "16GB", "gpu": "RTX 3050"}', 0),
    ("DELL", "Laptop", "Dell Latitude 5440", "Dell", "DELL-LAT-5440", '{"cpu": "i7-1365U", "ram": "16GB", "ssd": "512GB"}', 0),
    ("MAC", "Laptop", "MacBook Air M2", "Apple", "APPLE-MBA-M2", '{"chip": "M2", "ram": "16GB", "ssd": "512GB"}', 0),
    ("DELL24", "Màn hình", 'Màn hình Dell 24" P2422H', "Dell", "DELL-P2422H", '{"size": "24 inch", "panel": "IPS"}', 0),
    ("LG27", "Màn hình", 'Màn hình LG 27" 27UL500', "LG", "LG-27UL500", '{"size": "27 inch", "resolution": "4K"}', 0),
    ("MOUSE", "Phụ kiện", "Chuột Logitech M331", "Logitech", "LOGI-M331", '{"wireless": true}', 5),
    ("KEYBOARD", "Phụ kiện", "Bàn phím Logitech K120", "Logitech", "LOGI-K120", '{"layout": "US"}', 5),
    ("HDMI", "Phụ kiện", "Cáp HDMI 2m", "Ugreen", "UGREEN-HDMI-2M", '{"length": "2m"}', 10),
]
CATEGORIES: list[tuple[str, str]] = [("Laptop", "ASSET"), ("Màn hình", "ASSET"), ("Phụ kiện", "CONSUMABLE")]
PRICES = {"ACER": 21_900_000, "DELL": 24_500_000, "MAC": 26_990_000, "DELL24": 4_590_000, "LG27": 5_290_000}
SUPPLIERS = {"ACER": "Phong Vũ", "DELL": "FPT Synnex", "MAC": "Digiworld", "DELL24": "An Phát PC", "LG27": "An Phát PC"}

# device key (= asset tag suffix), model key, location, warranty in days from today (negative = expired)
DEVICES: list[tuple[str, str, str, int]] = [
    ("ACER-01", "ACER", "Tầng 3 - Khu A", 500),
    ("ACER-02", "ACER", "Kho tầng 1", 3),
    ("ACER-03", "ACER", "Tầng 2 - Kế toán", 6),
    ("ACER-04", "ACER", "Phòng IT", 80),
    ("ACER-05", "ACER", "Kho tầng 1", 380),
    ("ACER-06", "ACER", "Kho tầng 1", 420),
    ("DELL-01", "DELL", "Tầng 3 - Khu A", 12),
    ("DELL-02", "DELL", "Tầng 2 - Nhân sự", 560),
    ("DELL-03", "DELL", "Tầng 3 - Khu A", 610),
    ("DELL-04", "DELL", "Tầng 3 - Khu B", 700),
    ("DELL-05", "DELL", "Phòng IT", 27),
    ("DELL-06", "DELL", "Kho tầng 1", 390),
    ("DELL-07", "DELL", "Kho tầng 1", 730),
    ("DELL-08", "DELL", "Kho tầng 1", 540),
    ("MAC-01", "MAC", "Tầng 5 - Kinh doanh", 640),
    ("MAC-02", "MAC", "Tầng 3 - Khu B", 45),
    ("MAC-03", "MAC", "Tầng 5 - Marketing", 400),
    ("MAC-04", "MAC", "Tầng 5 - Vận hành", 450),
    ("MAC-05", "MAC", "Kho tầng 1", 650),
    ("DELL24-01", "DELL24", "Tầng 3 - Khu A", 800),
    ("DELL24-02", "DELL24", "Tầng 3 - Khu B", 20),
    ("DELL24-03", "DELL24", "Tầng 5 - Vận hành", 900),
    ("DELL24-04", "DELL24", "Kho tầng 1", 480),
    ("DELL24-05", "DELL24", "Kho tầng 1", 520),
    ("DELL24-06", "DELL24", "Kho tầng 1", 610),
    ("LG27-01", "LG27", "Tầng 5 - Marketing", 590),
    ("LG27-02", "LG27", "Tầng 5 - Kinh doanh", 60),
    ("LG27-03", "LG27", "Kho tầng 1", -15),
    ("LG27-04", "LG27", "Kho tầng 1", 700),
    ("LG27-05", "LG27", "Kho tầng 1", 750),
]

MOUSE_REQUEST_REASONS = [
    "Chuột cũ bị đúp click, cần thay gấp",
    "Chuột không dây hết pin liên tục, xin cấp chuột mới",
    "Nhân viên mới chưa có chuột",
    "Chuột bị hỏng con lăn",
    "Cần thêm chuột để dùng ở phòng họp",
    "Chuột bị mất khi chuyển chỗ ngồi",
    "Đau cổ tay, xin đổi sang chuột công thái học",
    "Chuột kết nối chập chờn với laptop",
]


# --------------------------------------------------------------------------- #
# Sample attachments (small but valid files)
# --------------------------------------------------------------------------- #

def sample_png(color: tuple[int, int, int], size: int = 16) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    row = b"\x00" + bytes(color) * size
    raw = row * size
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def sample_pdf(title: str) -> bytes:
    safe = title.encode("ascii", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    content = b"BT /F1 14 Tf 72 720 Td (" + safe + b") Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % idx + obj + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref_at)
    return bytes(out)


# --------------------------------------------------------------------------- #
# Timeline: every step runs with a fake clock placed in the past
# --------------------------------------------------------------------------- #

class Timeline:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.today = now.astimezone(VN_TZ).date()
        self._last: datetime | None = None

    def at(self, days_ago: int, hour: int, minute: int = 0) -> datetime:
        """A moment `days_ago` days before today at hh:mm Vietnam time, as UTC."""
        day = self.today - timedelta(days=days_ago)
        moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=VN_TZ).astimezone(timezone.utc)
        if moment >= self.now:
            raise RuntimeError(f"Timeline step {moment.isoformat()} is not in the past")
        return moment

    def future(self, days: int, hour: int = 17) -> datetime:
        day = self.today + timedelta(days=days)
        return datetime(day.year, day.month, day.day, hour, 0, tzinfo=VN_TZ).astimezone(timezone.utc)

    @contextmanager
    def step(self, days_ago: int, hour: int, minute: int = 0) -> Generator[datetime, None, None]:
        moment = self.at(days_ago, hour, minute)
        if self._last is not None and moment <= self._last:
            raise RuntimeError(f"Timeline out of order: {moment.isoformat()} <= {self._last.isoformat()}")
        self._last = moment
        with override_utc_now(moment):
            yield moment


# --------------------------------------------------------------------------- #
# Seeder: thin helpers over the real services (one fresh session per call, like the API)
# --------------------------------------------------------------------------- #

class DemoSeeder:
    def __init__(self, now: datetime, rng: random.Random) -> None:
        self.tl = Timeline(now)
        self.rng = rng
        self.users_svc = UsersService()
        self.auth_svc = AuthService()
        self.devices_svc = DevicesService()
        self.assign_svc = AssignmentsService()
        self.requests_svc = RequestsService()
        self.notif_svc = NotificationsService()
        self.user_ids: dict[str, str] = {}
        self.category_ids: dict[str, str] = {}
        self.model_ids: dict[str, str] = {}
        self.device_ids: dict[str, str] = {}
        self.handover_ids: dict[str, str] = {}

    # ---- plumbing ---------------------------------------------------------
    def _run(self, fn: Callable[[Session], T]) -> T:
        with SessionLocal() as session:
            return fn(session)

    def _actor(self, session: Session, username: str) -> User:
        user = session.get(User, self.user_ids[username])
        assert user is not None
        return user

    # ---- accounts / auth -------------------------------------------------
    def bootstrap_admin(self) -> None:
        """The very first ADMIN cannot be created through a service (no actor yet)."""

        def _do(session: Session) -> None:
            with begin_immediate(session):
                admin = User(
                    username="admin",
                    email="admin@example.com",
                    full_name="Nguyễn Quản Trị",
                    date_of_birth=date(1990, 5, 15),
                    joined_at=date(2019, 3, 1),
                    phone="0901000001",
                    department="Phòng IT",
                    password_hash=hash_password(ADMIN_PASSWORD),
                    role="ADMIN",
                    is_active=True,
                    must_change_password=False,
                )
                session.add(admin)
                session.flush()
                self.user_ids["admin"] = admin.id

        self._run(_do)

    def create_user(self, spec: UserSpec, temp_password: str) -> None:
        def _do(session: Session) -> None:
            out = self.users_svc.create_user(
                session,
                self._actor(session, "admin"),
                UserCreate(
                    username=spec.username,
                    email=f"{spec.username}@example.com",
                    full_name=spec.full_name,
                    date_of_birth=spec.date_of_birth,
                    joined_at=spec.joined_at,
                    phone=spec.phone,
                    department=spec.department,
                    role="USER",
                    temp_password=temp_password,
                ),
            )
            self.user_ids[spec.username] = out.user.id

        self._run(_do)

    def login_ok(self, username: str, password: str, ip: str, ua: str = UA_CHROME) -> None:
        self._run(lambda s: self.auth_svc.login(s, LoginRequest(username=username, password=password), ip, ua))

    def login_fail(self, username: str, password: str, ip: str, ua: str) -> None:
        def _do(session: Session) -> None:
            try:
                self.auth_svc.login(session, LoginRequest(username=username, password=password), ip, ua)
            except AppException:
                return
            raise RuntimeError(f"Login for {username} unexpectedly succeeded")

        self._run(_do)

    def change_password(self, username: str, current: str, new: str, ip: str) -> None:
        self._run(
            lambda s: self.auth_svc.change_password(
                s,
                self._actor(s, username),
                ChangePasswordRequest(current_password=current, new_password=new),
                ip,
                UA_CHROME,
            )
        )

    def lock(self, username: str) -> None:
        self._run(lambda s: self.users_svc.lock_user(s, self._actor(s, "admin"), self.user_ids[username]))

    def unlock(self, username: str) -> None:
        self._run(lambda s: self.users_svc.unlock_user(s, self._actor(s, "admin"), self.user_ids[username]))

    # ---- catalog / stock --------------------------------------------------
    def create_category(self, name: str, kind: str) -> None:
        def _do(session: Session) -> None:
            out = self.devices_svc.create_category(session, self._actor(session, "admin"), CategoryCreate(name=name, kind=kind))
            self.category_ids[name] = out.id

        self._run(_do)

    def create_model(self, key: str, category: str, name: str, brand: str, code: str, specs: str, min_threshold: int) -> None:
        def _do(session: Session) -> None:
            out = self.devices_svc.create_model(
                session,
                self._actor(session, "admin"),
                DeviceModelCreate(
                    category_id=self.category_ids[category],
                    name=name,
                    brand=brand,
                    model_code=code,
                    specs_json=specs,
                    initial_stock=0,
                    min_threshold=min_threshold,
                ),
            )
            self.model_ids[key] = out.id

        self._run(_do)

    def adjust_stock(self, model_key: str, delta: int, reason: str) -> None:
        def _do(session: Session) -> None:
            version = session.scalar(select(StockItem.version).where(StockItem.model_id == self.model_ids[model_key]))
            assert version is not None
            self.devices_svc.adjust_stock(
                session,
                self._actor(session, "admin"),
                self.model_ids[model_key],
                StockAdjustRequest(delta=delta, version=version, reason=reason),
            )

        self._run(_do)

    def create_device(self, key: str, model_key: str, location: str, warranty_days: int) -> None:
        number = key.rsplit("-", 1)[1]
        model_name = next(m[2] for m in MODELS if m[0] == model_key)
        serial = f"SN-{key}-{self.rng.randint(100000, 999999)}"

        def _do(session: Session) -> None:
            out = self.devices_svc.create_device(
                session,
                self._actor(session, "admin"),
                DeviceCreate(
                    model_id=self.model_ids[model_key],
                    name=f"{model_name} #{number}",
                    asset_tag=f"IT-{key}",
                    serial_number=serial,
                    location=location,
                    warranty_expire_at=self.tl.future(warranty_days),
                    purchase_price=PRICES[model_key],
                    supplier=SUPPLIERS[model_key],
                ),
            )
            assert not isinstance(out, list)
            self.device_ids[key] = out.id

        self._run(_do)

    # ---- devices / assignments -------------------------------------------
    def assign(self, device_key: str, username: str, note: str) -> None:
        self._run(
            lambda s: self.assign_svc.assign_device(
                s,
                self._actor(s, "admin"),
                AssignmentCreate(device_id=self.device_ids[device_key], assigned_to_user_id=self.user_ids[username], note=note),
            )
        )

    def return_device(self, device_key: str, target_status: str, note: str) -> None:
        def _do(session: Session) -> None:
            assignment_id = session.scalar(
                select(Assignment.id).where(
                    Assignment.device_id == self.device_ids[device_key],
                    Assignment.returned_at.is_(None),
                )
            )
            assert assignment_id is not None, f"{device_key} has no open assignment"
            self.assign_svc.return_device(
                session,
                self._actor(session, "admin"),
                assignment_id,
                AssignmentReturnRequest(target_status=target_status, note=note),
            )

        self._run(_do)

    def set_status(self, device_key: str, status: str) -> None:
        def _do(session: Session) -> None:
            version = session.scalar(select(Device.version).where(Device.id == self.device_ids[device_key]))
            assert version is not None
            self.devices_svc.change_device_status(
                session,
                self._actor(session, "admin"),
                self.device_ids[device_key],
                DeviceStatusUpdate(status=status, version=version),
            )

        self._run(_do)

    def handover(
        self,
        name: str,
        device_key: str,
        from_user: str,
        to_user: str,
        *,
        report_type: str,
        note: str,
        filename: str,
        content_type: str,
        data: bytes,
        due_at: datetime | None = None,
    ) -> None:
        def _do(session: Session) -> None:
            out = self.assign_svc.create_handover(
                session,
                self._actor(session, from_user),
                device_id=self.device_ids[device_key],
                to_user_id=self.user_ids[to_user],
                report_type=report_type,
                due_at=due_at,
                note=note,
                filename=filename,
                content_type=content_type,
                file_bytes=data,
            )
            self.handover_ids[name] = out.id

        self._run(_do)

    def confirm(self, name: str, status: str, note: str | None = None) -> None:
        self._run(
            lambda s: self.assign_svc.confirm_handover(
                s, self._actor(s, "admin"), self.handover_ids[name], HandoverConfirmRequest(status=status, note=note)
            )
        )

    # ---- requests ---------------------------------------------------------
    def request(self, username: str, items: list[tuple[str, int]], reason: str) -> str:
        def _do(session: Session) -> str:
            out = self.requests_svc.create_request(
                session,
                self._actor(session, username),
                RequestCreate(
                    reason=reason,
                    items=[RequestItemCreate(model_id=self.model_ids[k], quantity_requested=q) for k, q in items],
                ),
            )
            return out.id

        return self._run(_do)

    def approve(self, request_id: str) -> None:
        self._run(lambda s: self.requests_svc.approve_request(s, self._actor(s, "admin"), request_id))

    def reject(self, request_id: str, reason: str) -> None:
        self._run(lambda s: self.requests_svc.reject_request(s, self._actor(s, "admin"), request_id, RequestReject(reject_reason=reason)))

    def fulfill(self, request_id: str, note: str) -> None:
        self._run(lambda s: self.requests_svc.fulfill_request(s, self._actor(s, "admin"), request_id, RequestFulfill(note=note)))

    def close_request(self, request_id: str, note: str) -> None:
        self._run(lambda s: self.requests_svc.close_partial_request(s, self._actor(s, "admin"), request_id, note))

    def cancel(self, username: str, request_id: str) -> None:
        self._run(lambda s: self.requests_svc.cancel_request(s, self._actor(s, username), request_id))

    # ---- notifications ----------------------------------------------------
    def read_notifications_before(self, username: str, cutoff: datetime) -> None:
        def _do(session: Session) -> None:
            ids = list(
                session.scalars(
                    select(Notification.id)
                    .where(
                        Notification.recipient_id == self.user_ids[username],
                        Notification.is_read.is_(False),
                        Notification.created_at < cutoff,
                    )
                    .order_by(Notification.created_at)
                )
            )
            for notif_id in ids:
                self.notif_svc.mark_read(session, self.user_ids[username], notif_id)

        self._run(_do)

    # ======================================================================= #
    # The story, in chronological order (days before today, Vietnam time)
    # ======================================================================= #
    def build(self) -> None:
        tl = self.tl
        admin_ip = "10.0.0.2"

        # -- Day -90: system setup --------------------------------------------
        with tl.step(90, 8, 0):
            self.bootstrap_admin()
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
        with tl.step(90, 9, 0):
            for name, kind in CATEGORIES:
                self.create_category(name, kind)
            for key, category, name, brand, code, specs, threshold in MODELS:
                self.create_model(key, category, name, brand, code, specs, threshold)

        # -- Day -89: staff accounts; everyone logs in and changes the temp password
        with tl.step(89, 9, 0):
            for spec in [*USERS, LOCKED_USER]:
                self.create_user(spec, WELCOME_PASSWORD)
        for idx, spec in enumerate([*USERS, LOCKED_USER]):
            with tl.step(89, 10, idx * 6):
                ip = f"10.0.1.{20 + idx}"
                self.login_ok(spec.username, WELCOME_PASSWORD, ip)
                self.change_password(spec.username, WELCOME_PASSWORD, USER_PASSWORD, ip)

        # -- Day -75/-74: purchase devices, import consumables -------------------
        with tl.step(75, 8, 30):
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
            for key, model_key, location, warranty in DEVICES:
                if model_key in ("ACER", "DELL"):
                    self.create_device(key, model_key, location, warranty)
        with tl.step(74, 9, 0):
            for key, model_key, location, warranty in DEVICES:
                if model_key not in ("ACER", "DELL"):
                    self.create_device(key, model_key, location, warranty)
        with tl.step(74, 14, 0):
            self.adjust_stock("MOUSE", 15, "Nhập kho đợt 1 - PO-2026-081")
            self.adjust_stock("KEYBOARD", 20, "Nhập kho đợt 1 - PO-2026-081")
            self.adjust_stock("HDMI", 50, "Nhập kho đợt 1 - PO-2026-082")

        # -- Day -72 .. -60: first allocations -----------------------------------
        with tl.step(72, 9, 0):
            self.assign("DELL-06", "bob", "Cấp laptop làm việc")
        with tl.step(70, 9, 0):
            self.assign("DELL-01", "alice", "Cấp laptop làm việc")
            self.assign("DELL24-01", "alice", "Màn hình phụ cho lập trình")
            self.assign("ACER-05", "dung", "Cấp laptop làm việc")
            self.assign("ACER-06", "hung", "Cấp laptop làm việc")
            self.assign("DELL-07", "tuan", "Cấp laptop làm việc")
        with tl.step(65, 10, 0):
            self.assign("DELL-04", "bob", "Đổi sang máy cấu hình cao hơn")
            self.assign("DELL24-02", "bob", "Màn hình phụ")
        with tl.step(62, 10, 0):
            self.lock("hung")  # reclaims ACER-06 back to stock
        with tl.step(61, 9, 0):
            self.unlock("hung")
        with tl.step(60, 9, 0):
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
            self.assign("ACER-03", "dung", "Cấp laptop cho kế toán")
            self.assign("DELL-05", "em.hoang", "Cấp laptop làm việc")
            tuan_req = self.request("tuan", [("MOUSE", 1), ("KEYBOARD", 1), ("HDMI", 1)], "Bộ phụ kiện cho chỗ ngồi mới")
        with tl.step(60, 14, 0):
            self.approve(tuan_req)
        with tl.step(59, 9, 30):
            self.fulfill(tuan_req, "Cấp đủ bộ phụ kiện")

        # -- Day -55 .. -35 ------------------------------------------------------
        with tl.step(55, 9, 0):
            self.assign("MAC-02", "charlie", "MacBook cho thiết kế")
        with tl.step(50, 9, 0):
            self.assign("MAC-03", "giang", "MacBook cho marketing")
            self.assign("ACER-04", "giang", "Máy dựng video")
        with tl.step(50, 15, 0):
            self.adjust_stock("MOUSE", -6, "Xuất cho phòng họp tầng 3")
        with tl.step(45, 9, 0):
            self.assign("DELL24-03", "hung", "Màn hình giám sát hệ thống")
            self.assign("MAC-04", "hung", "Máy đi công tác")
        with tl.step(40, 9, 0):
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
            self.assign("MAC-01", "phuong", "MacBook cho kinh doanh")
            self.assign("LG27-02", "phuong", "Màn hình trình chiếu")
            charlie_req = self.request("charlie", [("HDMI", 2)], "Cần cáp HDMI để nối màn hình thứ hai")
        with tl.step(39, 10, 0):
            self.approve(charlie_req)
        with tl.step(38, 11, 0):
            self.close_request(charlie_req, "Phòng họp đã có cáp dự phòng, đóng yêu cầu")
        with tl.step(35, 9, 0):
            self.return_device("DELL-06", "REPAIRING", "Pin phồng, gửi bảo hành")
        with tl.step(35, 14, 0):
            self.adjust_stock("KEYBOARD", -8, "Cấp cho phòng đào tạo")

        # -- Day -30 .. -16 ------------------------------------------------------
        with tl.step(30, 9, 0):
            self.assign("DELL-02", "dung", "Máy thứ hai cho đối soát cuối năm")
        with tl.step(30, 14, 0):
            self.adjust_stock("HDMI", -10, "Lắp đặt phòng họp tầng 5")
        with tl.step(28, 10, 0):
            self.set_status("ACER-05", "RETIRED")
        with tl.step(25, 9, 0):
            self.assign("LG27-01", "giang", "Màn hình dựng video")
        with tl.step(25, 15, 0):
            self.set_status("DELL-06", "RETIRED")
        with tl.step(20, 8, 31):
            self.login_fail("alice", "Alice@2025", "10.0.1.20", UA_CHROME)
        with tl.step(20, 8, 32):
            self.login_ok("alice", USER_PASSWORD, "10.0.1.20")
        with tl.step(20, 9, 0):
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
            self.assign("DELL-03", "hung", "Máy dự phòng cho trực vận hành")
            self.return_device("DELL-05", "REPAIRING", "Màn hình bị sọc ngang")
        with tl.step(18, 10, 0):
            self.set_status("MAC-04", "LOST")
        with tl.step(16, 14, 0):
            self.adjust_stock("MOUSE", -5, "Thanh lý chuột hỏng")

        # -- Day -15 .. -10 ------------------------------------------------------
        with tl.step(15, 8, 5):
            self.login_fail("admin", "admin123", "203.113.45.10", UA_CURL)
        with tl.step(15, 8, 6):
            self.login_fail("admin", "Admin@2025", "203.113.45.10", UA_CURL)
        with tl.step(15, 8, 10):
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
        with tl.step(14, 9, 0):
            dung_req = self.request("dung", [("MOUSE", 5)], "Xin 5 chuột cho nhóm kế toán mới")
        with tl.step(14, 10, 0):
            self.approve(dung_req)
        with tl.step(14, 10, 30):
            self.fulfill(dung_req, "Kho chỉ còn 3, cấp trước 3 chiếc")  # -> PARTIALLY_FULFILLED (3/5)
        with tl.step(12, 9, 0):
            self.set_status("ACER-04", "REPAIRING")
        with tl.step(12, 14, 0):
            self.handover(
                "loan_overdue",
                "LG27-01",
                "giang",
                "bob",
                report_type="LOAN",
                due_at=tl.at(2, 17, 0),
                note="Cho mượn màn hình để demo sản phẩm",
                filename="bien-ban-cho-muon-LG27-01.pdf",
                content_type="application/pdf",
                data=sample_pdf("Bien ban cho muon IT-LG27-01: giang -> bob"),
            )
        with tl.step(11, 9, 0):
            phuong_req = self.request("phuong", [("MAC", 1)], "Xin đổi MacBook mới vì máy hiện tại chậm")
        with tl.step(11, 14, 0):
            self.reject(phuong_req, "Máy hiện tại còn bảo hành và đủ cấu hình, chưa đủ điều kiện đổi")
        with tl.step(10, 9, 0):
            self.lock("tuan")  # reclaims DELL-07 and returns 3 consumables to stock (RETURN)

        # -- Day -9 .. -4: traceability chain on IT-ACER-01 + other handovers ----
        with tl.step(9, 9, 0):
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
            self.assign("ACER-01", "alice", "Cấp laptop Acer Nitro cho dự án mới")
        with tl.step(8, 10, 0):
            self.adjust_stock("MOUSE", 2, "Nhập bổ sung - PO-2026-117")
        with tl.step(7, 10, 0):
            self.login_ok("alice", USER_PASSWORD, "10.0.1.20")
            self.handover(
                "chain_alice_bob",
                "ACER-01",
                "alice",
                "bob",
                report_type="TRANSFER",
                note="Bàn giao do chuyển dự án",
                filename="anh-ban-giao-ACER-01-alice-bob.png",
                content_type="image/png",
                data=sample_png((52, 120, 200)),
            )
        with tl.step(7, 15, 0):
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
            self.confirm("chain_alice_bob", "CONFIRMED", "Đã kiểm tra biên bản")
        with tl.step(6, 2, 13):
            self.login_fail("root", "toor", "45.77.12.9", UA_SCRIPT)
        with tl.step(6, 2, 14):
            self.login_fail("administrator", "123456", "45.77.12.9", UA_SCRIPT)
        with tl.step(6, 10, 0):
            self.handover(
                "disputed",
                "MAC-01",
                "phuong",
                "giang",
                report_type="TRANSFER",
                note="Bàn giao MacBook cho marketing",
                filename="bien-ban-ban-giao-MAC-01.pdf",
                content_type="application/pdf",
                data=sample_pdf("Bien ban ban giao IT-MAC-01: phuong -> giang"),
            )
        with tl.step(5, 9, 0):
            self.handover(
                "pending",
                "DELL-02",
                "dung",
                "em.hoang",
                report_type="TRANSFER",
                note="Bàn giao máy cho phòng nhân sự",
                filename="anh-ban-giao-DELL-02.png",
                content_type="image/png",
                data=sample_png((40, 160, 90)),
            )
        with tl.step(5, 11, 0):
            self.confirm("disputed", "DISPUTED", "Biên bản thiếu chữ ký người nhận")
        with tl.step(4, 14, 0):
            self.login_ok("bob", USER_PASSWORD, "10.0.1.21")
            self.handover(
                "chain_bob_charlie",
                "ACER-01",
                "bob",
                "charlie",
                report_type="TRANSFER",
                note="Bàn giao lại cho nhóm thiết kế",
                filename="bien-ban-ban-giao-ACER-01-bob-charlie.pdf",
                content_type="application/pdf",
                data=sample_pdf("Bien ban ban giao IT-ACER-01: bob -> charlie"),
            )
        with tl.step(4, 16, 30):
            self.login_ok("admin", ADMIN_PASSWORD, admin_ip)
            self.confirm("chain_bob_charlie", "CONFIRMED", "Đã kiểm tra biên bản")

        # -- Day -3 .. -2 --------------------------------------------------------
        with tl.step(3, 15, 0):
            self.handover(
                "loan_due_soon",
                "DELL-03",
                "hung",
                "alice",
                report_type="LOAN",
                due_at=tl.future(2),
                note="Cho mượn máy dự phòng trong lúc máy chính bảo trì",
                filename="bien-ban-cho-muon-DELL-03.pdf",
                content_type="application/pdf",
                data=sample_pdf("Bien ban cho muon IT-DELL-03: hung -> alice"),
            )
        for minute in range(5):  # brute force on bob -> temporary lockout (already expired today)
            with tl.step(3, 21, minute):
                self.login_fail("bob", f"bob{minute}2024", "113.161.70.5", UA_SCRIPT)
        with tl.step(3, 21, 30):
            self.login_ok("bob", USER_PASSWORD, "14.161.20.8", UA_SAFARI)
        with tl.step(2, 9, 30):
            em_req = self.request("em.hoang", [("KEYBOARD", 1)], "Bàn phím bị liệt phím Enter")
        with tl.step(2, 10, 15):
            self.cancel("em.hoang", em_req)
        with tl.step(2, 11, 0):
            giang_req = self.request("giang", [("HDMI", 2)], "Cần cáp HDMI cho buổi workshop")
        with tl.step(2, 16, 0):
            self.approve(giang_req)

        # -- Day -1: 20 people ask for the last 3 mice ---------------------------
        requesters = [u.username for u in USERS] * 3
        self.rng.shuffle(requesters)
        for idx, username in enumerate(requesters[:20]):
            with tl.step(1, 8 + (idx * 25) // 60, (idx * 25) % 60):
                self.request(username, [("MOUSE", 1)], self.rng.choice(MOUSE_REQUEST_REASONS))
        with tl.step(1, 17, 30):
            self.create_user(NEWBIE_USER, NEWBIE_PASSWORD)  # still must_change_password=True
        with tl.step(1, 18, 0):
            self.read_notifications_before("admin", tl.at(8, 0, 0))
            for spec in USERS:
                self.read_notifications_before(spec.username, tl.at(15, 0, 0))

    def run_jobs_now(self) -> None:
        """Scheduler jobs at the real current time: warranty, overdue loan and pending-handover alerts."""
        check_expiring_warranties()
        check_overdue_loans()
        check_pending_handovers_too_long()


# --------------------------------------------------------------------------- #
# Verification + summary
# --------------------------------------------------------------------------- #

def verify_demo_data(session: Session) -> dict[str, object]:
    """Consistency checks after seeding. Raises AssertionError on any violation."""
    stocks = list(session.scalars(select(StockItem)))
    assert all(s.quantity >= 0 for s in stocks), "Negative stock quantity"
    negative_moves = session.scalar(select(func.count(StockMovement.id)).where(StockMovement.quantity_after < 0))
    assert negative_moves == 0, "Stock movement with negative quantity_after"

    open_per_device = session.execute(
        select(Assignment.device_id, func.count(Assignment.id))
        .where(Assignment.device_id.is_not(None), Assignment.returned_at.is_(None))
        .group_by(Assignment.device_id)
    ).all()
    open_map = {device_id: int(cnt) for device_id, cnt in open_per_device}
    assert all(cnt <= 1 for cnt in open_map.values()), "Device with more than 1 open assignment"

    devices = list(session.scalars(select(Device).where(Device.deleted_at.is_(None))))
    for dev in devices:
        expected = 1 if dev.status == "ASSIGNED" else 0
        assert open_map.get(dev.id, 0) == expected, f"{dev.asset_tag} ({dev.status}) has {open_map.get(dev.id, 0)} open assignments"

    for rep in session.scalars(select(HandoverReport).where(HandoverReport.status == "PENDING_CONFIRM")):
        asn = session.get(Assignment, rep.new_assignment_id)
        assert asn is not None and asn.returned_at is None and asn.assigned_to_user_id == rep.to_user_id

    counts = {
        "audit_logs": session.scalar(select(func.count(AuditLog.id))) or 0,
        "auth_logs": session.scalar(select(func.count(AuthLog.id))) or 0,
        "notifications": session.scalar(select(func.count(Notification.id))) or 0,
        "stock_movements": session.scalar(select(func.count(StockMovement.id))) or 0,
        "assignments": session.scalar(select(func.count(Assignment.id))) or 0,
        "attachments": session.scalar(select(func.count(Attachment.id))) or 0,
    }
    for name, value in counts.items():
        assert value > 0, f"No {name} generated"

    return {
        **counts,
        "devices_by_status": dict(Counter(d.status for d in devices)),
        "requests_by_status": dict(
            Counter(session.scalars(select(Request.status).where(Request.deleted_at.is_(None))))
        ),
        "handovers_by_status": dict(Counter(session.scalars(select(HandoverReport.status)))),
    }


def print_summary(summary: dict[str, object]) -> None:
    rows = [
        ("admin", ADMIN_PASSWORD, "ADMIN", "Quản trị viên"),
        *[(u.username, USER_PASSWORD, "USER", f"{u.full_name} - {u.department}") for u in USERS],
        (NEWBIE_USER.username, NEWBIE_PASSWORD, "USER", "Mới tạo, bắt buộc đổi mật khẩu lần đầu"),
        (LOCKED_USER.username, USER_PASSWORD, "USER", "Đã bị khóa - không đăng nhập được"),
    ]
    print("\n=== Seed demo hoàn tất ===")
    for key in ("devices_by_status", "requests_by_status", "handovers_by_status"):
        print(f"{key}: {summary[key]}")
    print(
        "audit_logs={audit_logs} auth_logs={auth_logs} notifications={notifications} "
        "stock_movements={stock_movements} attachments={attachments}".format(**summary)
    )
    print("\nTài khoản demo:")
    print(f"{'Username':<10} {'Mật khẩu':<15} {'Role':<6} Ghi chú")
    print("-" * 72)
    for username, password, role, note in rows:
        print(f"{username:<10} {password:<15} {role:<6} {note}")


# --------------------------------------------------------------------------- #
# Guard rails, reset, entrypoint
# --------------------------------------------------------------------------- #

def _sqlite_file(database_url: str) -> Path | None:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return None
    return Path(url.database).resolve()


def _alembic_upgrade_head() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "alembic"))
    command.upgrade(cfg, "head")


def reset_database() -> None:
    settings = get_settings()
    db_file = _sqlite_file(settings.DATABASE_URL)
    if db_file is None:
        raise SeedRefused("--reset chỉ hỗ trợ DATABASE_URL dạng file SQLite")

    from app.core.database import engine

    engine.dispose()  # release file handles (required on Windows before deleting)
    for suffix in ("", "-wal", "-shm"):
        path = db_file.with_name(db_file.name + suffix)
        if path.exists():
            path.unlink()

    handovers_dir = (Path(settings.STORAGE_LOCAL_DIR).resolve() / "handovers")
    if handovers_dir.is_dir():
        shutil.rmtree(handovers_dir)


def seed_demo(reset: bool = False) -> dict[str, object]:
    settings = get_settings()
    if settings.APP_ENV.lower() == "production":
        raise SeedRefused("Từ chối chạy seed_demo khi APP_ENV=production")

    if reset:
        reset_database()
    _alembic_upgrade_head()

    with SessionLocal() as session:
        existing_users = session.scalar(select(func.count(User.id))) or 0
    if existing_users:
        raise SeedRefused(
            f"Database đã có {existing_users} user. seed_demo chỉ chạy trên DB trống; dùng --reset để xóa và tạo lại."
        )

    seeder = DemoSeeder(now=utc_now(), rng=random.Random(RANDOM_SEED))
    seeder.build()
    seeder.run_jobs_now()

    with SessionLocal() as session:
        return verify_demo_data(session)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Sinh dữ liệu demo cho frontend")
    parser.add_argument("--reset", action="store_true", help="Xóa file DB và storage/handovers, alembic upgrade head rồi seed")
    args = parser.parse_args(argv)

    try:
        summary = seed_demo(reset=args.reset)
    except SeedRefused as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    print_summary(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
