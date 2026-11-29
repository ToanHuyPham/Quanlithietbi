from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Header, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.dependencies import get_db, require_admin, require_verified_user
from app.core.pagination import PaginationParams, get_pagination_params
from app.core.responses import ApiResponse, ok
from app.modules.assignments.schemas import (
    AssignmentCreate,
    AssignmentOut,
    AssignmentReturnRequest,
    HandoverConfirmRequest,
    HandoverReportOut,
)
from app.modules.assignments.service import AssignmentsService
from app.modules.users.models import User

router = APIRouter(tags=["Assignments"])
_service = AssignmentsService()


@router.get("/assignments", response_model=ApiResponse[list[AssignmentOut]])
def list_assignments(
    params: PaginationParams = Depends(get_pagination_params),
    device_id: str | None = Query(None),
    user_id: str | None = Query(None),
    active_only: bool = Query(False),
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    items, meta = _service.list_assignments(
        db,
        user,
        params,
        device_id=device_id,
        user_id=user_id,
        active_only=active_only,
    )
    return ok(items, meta)


@router.post(
    "/assignments", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[AssignmentOut]
)
def assign_device(
    payload: AssignmentCreate,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.assign_device(db, admin, payload, idempotency_key=idempotency_key))


@router.post("/assignments/{assignment_id}/return", response_model=ApiResponse[AssignmentOut])
def return_device(
    assignment_id: str,
    payload: AssignmentReturnRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.return_device(db, admin, assignment_id, payload))


@router.get("/handovers", response_model=ApiResponse[list[HandoverReportOut]])
def list_handovers(
    params: PaginationParams = Depends(get_pagination_params),
    handover_status: str | None = Query(None, alias="status"),
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    items, meta = _service.list_handovers(db, user, params, status=handover_status)
    return ok(items, meta)


@router.get("/handovers/{handover_id}", response_model=ApiResponse[HandoverReportOut])
def get_handover(
    handover_id: str,
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.get_handover(db, user, handover_id))


@router.post(
    "/handovers", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[HandoverReportOut]
)
async def create_handover(
    device_id: str = Form(...),
    to_user_id: str = Form(...),
    report_type: Literal["TRANSFER", "LOAN"] = Form(
        "TRANSFER", description="TRANSFER (Bàn giao - cần Admin xác nhận) | LOAN (Cho mượn - chấp nhận luôn)"
    ),
    due_at: datetime | None = Form(None, description="Hạn trả dự kiến (tùy chọn cho LOAN)"),
    note: str | None = Form(None),
    file: UploadFile = File(...),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    file_bytes = await file.read()
    result = _service.create_handover(
        db,
        user,
        device_id=device_id,
        to_user_id=to_user_id,
        report_type=report_type,
        due_at=due_at,
        note=note,
        filename=file.filename,
        content_type=file.content_type,
        file_bytes=file_bytes,
        idempotency_key=idempotency_key,
    )
    return ok(result)


@router.post("/handovers/{handover_id}/confirm", response_model=ApiResponse[HandoverReportOut])
def confirm_handover(
    handover_id: str,
    payload: HandoverConfirmRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.confirm_handover(db, admin, handover_id, payload))


@router.get("/attachments/{attachment_id}/download")
def download_attachment(
    attachment_id: str,
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    attachment, path = _service.get_attachment_for_download(db, user, attachment_id)
    return FileResponse(
        path=path,
        media_type=attachment.content_type,
        filename=attachment.original_filename,
        headers={"X-Content-Type-Options": "nosniff"},
    )
