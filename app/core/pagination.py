from __future__ import annotations

import base64
import json
import math
from datetime import datetime
from typing import Literal

from fastapi import Query
from pydantic import BaseModel

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import PaginationMeta


class PaginationParams(BaseModel):
    page: int = 1
    page_size: int = 20
    sort_by: str = "created_at"
    sort_order: Literal["asc", "desc"] = "desc"


def get_pagination_params(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: str = Query("created_at"),
    sort_order: Literal["asc", "desc"] = Query("desc"),
) -> PaginationParams:
    return PaginationParams(
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


def build_pagination_meta(page: int, page_size: int, total: int) -> PaginationMeta:
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 0
    return PaginationMeta(
        page=page,
        page_size=page_size,
        total=total,
        total_pages=total_pages,
    )


def encode_cursor(created_at: datetime, item_id: str) -> str:
    payload = {
        "ts": created_at.strftime("%Y-%m-%dT%H:%M:%S.%f+00:00"),
        "id": item_id,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        payload = json.loads(raw.decode("utf-8"))
        ts = datetime.fromisoformat(payload["ts"])
        item_id = str(payload["id"])
        return ts, item_id
    except Exception as exc:
        raise AppException(400, ErrorCode.VALIDATION_ERROR, "Invalid pagination cursor") from exc
