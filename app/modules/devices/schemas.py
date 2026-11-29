from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class CategoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    kind: Literal["ASSET", "CONSUMABLE"]


class CategoryOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    name: str
    kind: str
    created_at: datetime


class DeviceModelCreate(BaseModel):
    category_id: str
    name: str = Field(..., min_length=1, max_length=150)
    brand: str = Field(..., min_length=1, max_length=100)
    model_code: str = Field(..., min_length=1, max_length=64)
    specs_json: str | None = None
    initial_stock: int = Field(0, ge=0)
    min_threshold: int = Field(0, ge=0)


class DeviceModelUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=150)
    brand: str | None = Field(None, min_length=1, max_length=100)
    specs_json: str | None = None


class DeviceModelOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    category_id: str
    name: str
    brand: str
    model_code: str
    specs_json: str | None
    kind: str | None = None
    stock_quantity: int | None = None
    stock_version: int | None = None
    created_at: datetime


class StockAdjustRequest(BaseModel):
    delta: int
    version: int = Field(..., ge=1)
    reason: str | None = Field(None, max_length=255)

    @field_validator("delta")
    @classmethod
    def delta_non_zero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("delta must not be 0")
        return v


class StockItemOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    model_id: str
    quantity: int
    min_threshold: int
    version: int
    updated_at: datetime


class StockMovementOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    model_id: str
    movement_type: str
    quantity_delta: int
    quantity_after: int
    actor_id: str
    reference_type: str | None
    reference_id: str | None
    note: str | None
    created_at: datetime


class DeviceCreate(BaseModel):
    model_id: str | None = None
    name: str = Field(..., min_length=1, max_length=150)
    asset_tag: str = Field(..., min_length=1, max_length=64)
    serial_number: str = Field(..., min_length=1, max_length=100)
    quantity: int = Field(1, ge=1, le=50)
    location: str | None = Field(None, max_length=150)
    warranty_expire_at: datetime | None = None
    purchase_price: float | None = Field(None, ge=0)
    supplier: str | None = Field(None, max_length=150)


class DeviceUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=150)
    location: str | None = Field(None, max_length=150)
    warranty_expire_at: datetime | None = None
    purchase_price: float | None = Field(None, ge=0)
    supplier: str | None = Field(None, max_length=150)
    version: int = Field(..., ge=1)


class DeviceStatusUpdate(BaseModel):
    status: Literal["IN_STOCK", "ASSIGNED", "REPAIRING", "LOST", "RETIRED"]
    version: int = Field(..., ge=1)


class DeviceAdminOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    model_id: str
    name: str
    asset_tag: str
    serial_number: str
    status: str
    location: str | None = None
    warranty_expire_at: datetime | None
    purchase_price: float | None
    supplier: str | None
    current_holder_id: str | None = None
    current_holder_username: str | None = None
    current_holder_full_name: str | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class DeviceUserOut(BaseModel):
    """Restricted schema for USER role: hides purchase_price, supplier, and other holders."""

    model_config = {"from_attributes": True}

    id: str
    model_id: str
    name: str
    asset_tag: str
    status: str
    location: str | None = None
    warranty_expire_at: datetime | None
