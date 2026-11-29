from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, Field


class RequestItemCreate(BaseModel):
    model_id: str
    quantity_requested: int = Field(1, ge=1, le=100)


class RequestCreate(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)
    items: list[RequestItemCreate] = Field(..., min_length=1, max_length=20)


class RequestReject(BaseModel):
    reject_reason: str = Field(..., min_length=3, max_length=500)


class RequestFulfill(BaseModel):
    device_ids: dict[str, list[str]] | None = None  # Optional map: model_id -> [device_id, ...]
    note: str | None = Field(None, max_length=500)


class RequestItemOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    model_id: str
    quantity_requested: int
    quantity_fulfilled: int


class RequestOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    requester_id: str
    status: str
    reason: str
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    reject_reason: str | None
    version: int
    items: list[RequestItemOut] = []
    created_at: datetime
    updated_at: datetime


class BacklogItemOut(BaseModel):
    request_id: str
    requester_id: str
    request_status: str
    request_created_at: datetime
    item_id: str
    model_id: str
    model_name: str
    quantity_requested: int
    quantity_fulfilled: int
    quantity_remaining: int
