from __future__ import annotations

import os
from datetime import date, timedelta

from argon2 import PasswordHasher
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal, begin_immediate, utc_now
from app.modules.devices.models import Category, Device, DeviceModel, StockItem
from app.modules.users.models import User

_ph = PasswordHasher()


def seed_data() -> None:
    """Idempotent seed script: 1 ADMIN, 3 USERs, categories, models, devices, and stock items.
    Refuses to run in production unless ALLOW_PROD_SEED=true is explicitly set.
    """
    settings = get_settings()
    if settings.APP_ENV.lower() == "production" and os.getenv("ALLOW_PROD_SEED", "").lower() != "true":
        raise RuntimeError(
            "Refusing to run seed_data() in production! Set ALLOW_PROD_SEED=true if you really intend to seed."
        )

    is_dev = settings.APP_ENV.lower() == "development"
    now = utc_now()
    with SessionLocal() as session:
        with begin_immediate(session):
            admin = session.scalar(select(User).where(User.username == "admin"))
            if admin is None:
                admin = User(
                    username="admin",
                    email="admin@company.local",
                    full_name="IT Administrator",
                    date_of_birth=date(1992, 5, 15),
                    joined_at=date(2021, 3, 1),
                    phone="0901000001",
                    department="IT Infrastructure",
                    password_hash=_ph.hash("Admin@123456"),
                    role="ADMIN",
                    is_active=True,
                    must_change_password=not is_dev,
                )
                session.add(admin)

            users_spec = [
                ("alice", "alice@company.local", "Nguyen Alice", "User@123456", date(1996, 8, 20), date(2023, 6, 10), "0901000002", "Engineering"),
                ("bob", "bob@company.local", "Tran Bob", "User@123456", date(1995, 11, 5), date(2022, 9, 15), "0901000003", "Product"),
                ("charlie", "charlie@company.local", "Le Charlie", "User@123456", date(1998, 2, 12), date(2024, 1, 8), "0901000004", "Design"),
            ]
            for username, email, full_name, raw_pw, dob, joined, phone, dept in users_spec:
                existing_u = session.scalar(select(User).where(User.username == username))
                if existing_u is None:
                    session.add(
                        User(
                            username=username,
                            email=email,
                            full_name=full_name,
                            date_of_birth=dob,
                            joined_at=joined,
                            phone=phone,
                            department=dept,
                            password_hash=_ph.hash(raw_pw),
                            role="USER",
                            is_active=True,
                            must_change_password=False,
                        )
                    )
                elif existing_u.date_of_birth is None:
                    existing_u.date_of_birth = dob
                    existing_u.joined_at = joined
                    existing_u.phone = phone
                    existing_u.department = dept

            cat_laptop = session.scalar(select(Category).where(Category.name == "Laptop"))
            if cat_laptop is None:
                cat_laptop = Category(name="Laptop", kind="ASSET")
                session.add(cat_laptop)
                session.flush()

            cat_acc = session.scalar(select(Category).where(Category.name == "Accessories"))
            if cat_acc is None:
                cat_acc = Category(name="Accessories", kind="CONSUMABLE")
                session.add(cat_acc)
                session.flush()

            model_dell = session.scalar(
                select(DeviceModel).where(DeviceModel.model_code == "DELL-LAT-5430")
            )
            if model_dell is None:
                model_dell = DeviceModel(
                    category_id=cat_laptop.id,
                    name="Dell Latitude 5430",
                    brand="Dell",
                    model_code="DELL-LAT-5430",
                    specs_json='{"cpu": "i7-1265U", "ram": "16GB", "ssd": "512GB"}',
                )
                session.add(model_dell)
                session.flush()

            model_acer = session.scalar(
                select(DeviceModel).where(DeviceModel.model_code == "ACER-NITRO-5")
            )
            if model_acer is None:
                model_acer = DeviceModel(
                    category_id=cat_laptop.id,
                    name="Acer Nitro 5",
                    brand="Acer",
                    model_code="ACER-NITRO-5",
                    specs_json='{"cpu": "i5-12500H", "ram": "16GB", "gpu": "RTX 3050"}',
                )
                session.add(model_acer)
                session.flush()

            model_mouse = session.scalar(
                select(DeviceModel).where(DeviceModel.model_code == "LOGI-MX-3S")
            )
            if model_mouse is None:
                model_mouse = DeviceModel(
                    category_id=cat_acc.id,
                    name="Logitech MX Master 3S",
                    brand="Logitech",
                    model_code="LOGI-MX-3S",
                    specs_json='{"wireless": true}',
                )
                session.add(model_mouse)
                session.flush()

                session.add(
                    StockItem(
                        model_id=model_mouse.id,
                        quantity=10,
                        min_threshold=3,
                    )
                )

            devices_spec = [
                (
                    model_dell.id,
                    "Dell Latitude 5430 #01",
                    "IT-LAP-001",
                    "SN-DELL-0001",
                    now + timedelta(days=25),
                    24500000,
                    "FPT Synnex",
                ),
                (
                    model_dell.id,
                    "Dell Latitude 5430 #02",
                    "IT-LAP-002",
                    "SN-DELL-0002",
                    now + timedelta(days=85),
                    24500000,
                    "FPT Synnex",
                ),
                (
                    model_acer.id,
                    "Acer Nitro 5 #01",
                    "IT-LAP-003",
                    "SN-ACER-0001",
                    now + timedelta(days=365),
                    21900000,
                    "Phong Vu",
                ),
            ]
            for model_id, name, asset_tag, serial, warranty, price, supplier in devices_spec:
                if session.scalar(select(Device).where(Device.asset_tag == asset_tag)) is None:
                    session.add(
                        Device(
                            model_id=model_id,
                            name=name,
                            asset_tag=asset_tag,
                            serial_number=serial,
                            status="IN_STOCK",
                            warranty_expire_at=warranty,
                            purchase_price=price,
                            supplier=supplier,
                        )
                    )

    print("Seed completed successfully.")


if __name__ == "__main__":
    seed_data()
