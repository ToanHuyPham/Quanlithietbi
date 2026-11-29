from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_db, require_admin
from app.core.responses import ApiResponse, ok
from app.modules.logs.schemas import AuditLogOut, AuthLogOut
from app.modules.logs.service import LogsService
from app.modules.users.models import User

router = APIRouter(prefix="/logs", tags=["Logs"])
_service = LogsService()


@router.get("/audit", response_model=ApiResponse[list[AuditLogOut]])
def list_audit_logs(
    cursor: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    actor_id: str | None = Query(None),
    entity_type: str | None = Query(None),
    entity_id: str | None = Query(None),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    items, meta = _service.get_audit_logs(
        db,
        limit=limit,
        cursor=cursor,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        date_from=date_from,
        date_to=date_to,
    )
    return ok(items, meta)


@router.get("/auth", response_model=ApiResponse[list[AuthLogOut]])
def list_auth_logs(
    cursor: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    username: str | None = Query(None),
    event_type: str | None = Query(None),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    items, meta = _service.get_auth_logs(
        db,
        limit=limit,
        cursor=cursor,
        username=username,
        event_type=event_type,
        date_from=date_from,
        date_to=date_to,
    )
    return ok(items, meta)
