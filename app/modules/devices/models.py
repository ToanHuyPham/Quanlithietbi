from enum import Enum

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, SoftDeleteMixin, TimestampMixin, UTCDateTime, check_in


class CategoryKind(str, Enum):
    ASSET = "ASSET"
    CONSUMABLE = "CONSUMABLE"


class DeviceStatus(str, Enum):
    IN_STOCK = "IN_STOCK"
    ASSIGNED = "ASSIGNED"
    REPAIRING = "REPAIRING"
    LOST = "LOST"
    RETIRED = "RETIRED"


class StockMovementType(str, Enum):
    IMPORT = "IMPORT"
    EXPORT = "EXPORT"
    ADJUST = "ADJUST"
    FULFILL = "FULFILL"
    RETURN = "RETURN"


class Category(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "categories"
    __table_args__ = (
        check_in("kind", CategoryKind, "ck_categories_kind"),
    )

    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)


class DeviceModel(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "device_models"
    __table_args__ = (
        Index("ix_device_models_category_id", "category_id"),
    )

    category_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("categories.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    brand: Mapped[str] = mapped_column(String(100), nullable=False)
    model_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    specs_json: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)


class Device(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "devices"
    __table_args__ = (
        check_in("status", DeviceStatus, "ck_devices_status"),
        Index("ix_devices_status", "status"),
        Index("ix_devices_model_status", "model_id", "status"),
        Index("ix_devices_warranty_expire_at", "warranty_expire_at"),
    )

    model_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("device_models.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    asset_tag: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    serial_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="IN_STOCK")
    location: Mapped[str | None] = mapped_column(String(150), nullable=True, default=None)
    warranty_expire_at: Mapped[object | None] = mapped_column(
        UTCDateTime(), nullable=True, default=None
    )
    purchase_price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True, default=None)
    supplier: Mapped[str | None] = mapped_column(String(150), nullable=True, default=None)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class StockItem(Base, TimestampMixin):
    __tablename__ = "stock_items"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_stock_items_quantity_non_negative"),
        CheckConstraint("min_threshold >= 0", name="ck_stock_items_min_threshold_non_negative"),
    )

    model_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("device_models.id"), unique=True, nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    min_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class StockMovement(Base, TimestampMixin):
    __tablename__ = "stock_movements"
    __table_args__ = (
        check_in("movement_type", StockMovementType, "ck_stock_movements_type"),
        CheckConstraint("quantity_delta != 0", name="ck_stock_movements_delta_nonzero"),
        CheckConstraint("quantity_after >= 0", name="ck_stock_movements_after_non_negative"),
        Index("ix_stock_movements_model_created", "model_id", "created_at"),
    )

    model_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("device_models.id"), nullable=False
    )
    movement_type: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_after: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(50), nullable=True, default=None)
    reference_id: Mapped[str | None] = mapped_column(String(36), nullable=True, default=None)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
