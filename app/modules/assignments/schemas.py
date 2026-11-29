from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AssignmentCreate(BaseModel):
    device_id: str
    assigned_to_user_id: str
    note: str | None = Field(None, max_length=500)


class AssignmentReturnRequest(BaseModel):
    target_status: Literal["IN_STOCK", "REPAIRING"] = "IN_STOCK"
    note: str | None = Field(None, max_length=500)


class AssignmentOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    device_id: str | None
    model_id: str
    quantity: int
    assigned_to_user_id: str
    assigned_to_username: str | None = None
    assigned_to_full_name: str | None = None
    assigned_by_user_id: str
    assigned_by_username: str | None = None
    device_name: str | None = None
    device_asset_tag: str | None = None
    request_id: str | None
    assigned_at: datetime
    returned_at: datetime | None
    note: str | None
    created_at: datetime


class AttachmentOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    handover_report_id: str
    original_filename: str
    content_type: str
    file_size: int
    uploaded_by_user_id: str
    created_at: datetime


class HandoverConfirmRequest(BaseModel):
    status: Literal["CONFIRMED", "DISPUTED"] = "CONFIRMED"
    note: str | None = Field(None, max_length=500)


class HandoverReportOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    device_id: str
    from_user_id: str
    to_user_id: str
    closed_assignment_id: str
    new_assignment_id: str
    report_type: str
    due_at: datetime | None = None
    status: str
    confirmed_by_user_id: str | None
    confirmed_at: datetime | None
    note: str | None
    attachments: list[AttachmentOut] = []
    created_at: datetime
