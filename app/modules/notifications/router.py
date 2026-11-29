from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_db, require_verified_user
from app.core.pagination import PaginationParams, get_pagination_params
from app.core.responses import ApiResponse, ok
from app.modules.notifications.schemas import NotificationOut, UnreadCountOut
from app.modules.notifications.service import NotificationsService
from app.modules.users.models import User

router = APIRouter(prefix="/notifications", tags=["Notifications"])
_service = NotificationsService()


@router.get("", response_model=ApiResponse[list[NotificationOut]])
def list_notifications(
    params: PaginationParams = Depends(get_pagination_params),
    is_read: bool | None = Query(None),
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    items, meta = _service.list_notifications(db, user.id, params, is_read=is_read)
    return ok(items, meta)


@router.get("/unread-count", response_model=ApiResponse[UnreadCountOut])
def unread_count(
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(UnreadCountOut(unread_count=_service.unread_count(db, user.id)))


@router.post("/{notification_id}/read", response_model=ApiResponse[NotificationOut])
def mark_read(
    notification_id: str,
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.mark_read(db, user.id, notification_id))


@router.post("/read-all", response_model=ApiResponse[dict])
def mark_all_read(
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    updated = _service.mark_all_read(db, user.id)
    return ok({"marked_read": updated})
