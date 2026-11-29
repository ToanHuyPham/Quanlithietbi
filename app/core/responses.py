from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class PaginationMeta(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int


class CursorMeta(BaseModel):
    next_cursor: str | None = None
    has_more: bool = False
    limit: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    success: bool = False
    error: ErrorDetail


class ApiResponse(BaseModel, Generic[T]):
    success: bool = True
    data: T
    meta: dict[str, Any] | PaginationMeta | CursorMeta | None = None


def ok(data: Any = None, meta: Any = None) -> dict[str, Any]:
    res: dict[str, Any] = {"success": True, "data": data}
    if meta is not None:
        res["meta"] = meta.model_dump() if isinstance(meta, BaseModel) else meta
    return res
