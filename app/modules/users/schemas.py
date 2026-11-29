from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: EmailStr
    full_name: str = Field(..., min_length=1, max_length=120)
    date_of_birth: date | None = None
    joined_at: date | None = None
    phone: str | None = Field(None, max_length=32)
    department: str | None = Field(None, max_length=100)
    role: Literal["ADMIN", "USER"] = "USER"
    temp_password: str | None = Field(None, min_length=8, max_length=128)


class UserUpdate(BaseModel):
    email: EmailStr | None = None
    full_name: str | None = Field(None, min_length=1, max_length=120)
    date_of_birth: date | None = None
    joined_at: date | None = None
    phone: str | None = Field(None, max_length=32)
    department: str | None = Field(None, max_length=100)
    role: Literal["ADMIN", "USER"] | None = None
    version: int = Field(..., ge=1)


class UserSelfUpdate(BaseModel):
    email: EmailStr | None = None
    full_name: str | None = Field(None, min_length=1, max_length=120)
    date_of_birth: date | None = None
    phone: str | None = Field(None, max_length=32)
    department: str | None = Field(None, max_length=100)
    version: int = Field(..., ge=1)


class UserAssignedDeviceOut(BaseModel):
    id: str
    name: str
    asset_tag: str
    serial_number: str
    assigned_at: datetime


class UserDirectoryOut(BaseModel):
    """Minimal user info for any authenticated user to pick a handover/loan recipient."""

    model_config = {"from_attributes": True}

    id: str
    username: str
    full_name: str
    department: str | None = None


class UserOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    username: str
    email: str
    full_name: str
    date_of_birth: date | None
    joined_at: date | None
    phone: str | None
    department: str | None
    assigned_devices_count: int = 0
    assigned_devices: list[UserAssignedDeviceOut] = []
    role: str
    is_active: bool
    must_change_password: bool
    locked_until: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class UserCreatedOut(BaseModel):
    user: UserOut
    temp_password: str


class ResetPasswordOut(BaseModel):
    user_id: str
    temp_password: str
