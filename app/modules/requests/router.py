from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_db, require_admin, require_verified_user
from app.core.pagination import PaginationParams, get_pagination_params
from app.core.responses import ApiResponse, ok
from app.modules.requests.schemas import (
    BacklogItemOut,
    RequestCreate,
    RequestFulfill,
    RequestOut,
    RequestReject,
)
from app.modules.requests.service import RequestsService
from app.modules.users.models import User

router = APIRouter(prefix="/requests", tags=["Requests"])
_service = RequestsService()


@router.get("", response_model=ApiResponse[list[RequestOut]])
def list_requests(
    params: PaginationParams = Depends(get_pagination_params),
    req_status: str | None = Query(None, alias="status"),
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    items, meta = _service.list_requests(db, user, params, status=req_status)
    return ok(items, meta)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[RequestOut])
def create_request(
    payload: RequestCreate,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.create_request(db, user, payload, idempotency_key=idempotency_key))


@router.get("/backlog", response_model=ApiResponse[list[BacklogItemOut]])
def list_backlog(
    limit: int = Query(100, ge=1, le=500),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.list_backlog(db, limit=limit))


@router.get("/{request_id}", response_model=ApiResponse[RequestOut])
def get_request(
    request_id: str,
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.get_request(db, user, request_id))


@router.post("/{request_id}/cancel", response_model=ApiResponse[RequestOut])
def cancel_request(
    request_id: str,
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.cancel_request(db, user, request_id))


@router.post("/{request_id}/close", response_model=ApiResponse[RequestOut])
def close_partial_request(
    request_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.close_partial_request(db, admin, request_id))


@router.post("/{request_id}/approve", response_model=ApiResponse[RequestOut])
def approve_request(
    request_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.approve_request(db, admin, request_id))


@router.post("/{request_id}/reject", response_model=ApiResponse[RequestOut])
def reject_request(
    request_id: str,
    payload: RequestReject,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.reject_request(db, admin, request_id, payload))


@router.post("/{request_id}/fulfill", response_model=ApiResponse[RequestOut])
def fulfill_request(
    request_id: str,
    payload: RequestFulfill,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.fulfill_request(db, admin, request_id, payload, idempotency_key=idempotency_key))
