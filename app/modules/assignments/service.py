from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import begin_immediate, run_with_sqlite_retry, utc_now
from app.core.exceptions import AppException, ErrorCode
from app.core.idempotency import (
    compute_request_hash,
    get_idempotent_response,
    save_idempotent_response,
)
from app.core.pagination import PaginationParams, build_pagination_meta
from app.core.responses import PaginationMeta
from app.core.storage import StorageBackend, get_storage, validate_upload_file
from app.modules.assignments.models import Assignment, Attachment, HandoverReport
from app.modules.assignments.repository import AssignmentsRepository
from app.modules.assignments.schemas import (
    AssignmentCreate,
    AssignmentOut,
    AssignmentReturnRequest,
    AttachmentOut,
    HandoverConfirmRequest,
    HandoverReportOut,
)
from app.modules.devices.models import Device, StockItem, StockMovement
from app.modules.logs.service import LogsService
from app.modules.notifications.service import NotificationsService
from app.modules.users.models import User
from app.modules.users.repository import UsersRepository


def _close_assignment_row(
    session: Session,
    assignment: Assignment,
    at: datetime,
    note: str | None = None,
) -> None:
    """Low-level primitive: the ONLY place in the codebase allowed to set assignments.returned_at."""
    assignment.returned_at = at
    if note:
        assignment.note = note
    session.flush()


def return_consumable(
    session: Session,
    assignment: Assignment,
    *,
    actor: User,
    at: datetime,
    reason: str,
    note: str | None = None,
    logs: LogsService | None = None,
) -> None:
    """Close a consumable (non-device) assignment, return quantity to stock, and log RETURN movement."""
    logs_svc = logs or LogsService()
    _close_assignment_row(session, assignment, at, note=note)

    stock_item = session.scalar(
        select(StockItem).where(StockItem.model_id == assignment.model_id)
    )
    if stock_item is not None:
        stock_item.quantity += assignment.quantity
        stock_item.version += 1
        stock_item.updated_at = at
        session.add(
            StockMovement(
                model_id=assignment.model_id,
                movement_type="RETURN",
                quantity_delta=assignment.quantity,
                quantity_after=stock_item.quantity,
                reference_type="assignment",
                reference_id=assignment.id,
                actor_id=actor.id,
                note=reason[:255],
            )
        )

    logs_svc.record_audit(
        session,
        actor_id=actor.id,
        action="DEVICE_RETURNED",
        entity_type="assignment",
        entity_id=assignment.id,
        before={"returned_at": None},
        after={"returned_at": at, "quantity_returned": assignment.quantity, "reason": reason},
    )


def close_active_assignment(
    session: Session,
    device_id: str,
    *,
    actor: User,
    reason: str,
    target_device_status: str | None = "IN_STOCK",
    note: str | None = None,
    logs: LogsService | None = None,
    notifications: NotificationsService | None = None,
) -> Assignment | None:
    """Close the active assignment on a device and resolve any PENDING_CONFIRM handover as DISPUTED.

    Must be called inside an active BEGIN IMMEDIATE transaction.
    """
    logs_svc = logs or LogsService()
    notif_svc = notifications or NotificationsService()

    active = session.scalar(
        select(Assignment).where(
            Assignment.device_id == device_id,
            Assignment.returned_at.is_(None),
        )
    )
    if active is None:
        return None

    now = utc_now()
    _close_assignment_row(session, active, now, note=note)

    pending_report = session.scalar(
        select(HandoverReport).where(
            HandoverReport.device_id == device_id,
            HandoverReport.status == "PENDING_CONFIRM",
        )
    )
    if pending_report is not None:
        pending_report.status = "DISPUTED"
        pending_report.confirmed_by_user_id = actor.id
        pending_report.confirmed_at = now
        pending_report.note = f"{pending_report.note} | {reason}" if pending_report.note else reason
        session.flush()

        logs_svc.record_audit(
            session,
            actor_id=actor.id,
            action="HANDOVER_DISPUTED",
            entity_type="handover_report",
            entity_id=pending_report.id,
            before={"status": "PENDING_CONFIRM"},
            after={"status": "DISPUTED", "reason": reason},
        )

        admin_ids = list(
            session.scalars(
                select(User.id).where(
                    User.role == "ADMIN",
                    User.is_active.is_(True),
                    User.deleted_at.is_(None),
                )
            )
        )
        recipient_ids = {pending_report.from_user_id, pending_report.to_user_id, *admin_ids}
        for uid in recipient_ids:
            notif_svc.create_in_tx(
                session,
                recipient_id=uid,
                notif_type="HANDOVER_CONFIRMED",
                title="Biên bản bàn giao bị hủy do thu hồi/đổi trạng thái",
                message=f"Biên bản bàn giao bị đánh dấu DISPUTED: {reason}",
                entity_type="handover_report",
                entity_id=pending_report.id,
            )

    if target_device_status is not None:
        session.execute(
            update(Device)
            .where(Device.id == device_id, Device.status == "ASSIGNED")
            .values(
                status=target_device_status,
                version=Device.version + 1,
                updated_at=now,
            )
        )

    logs_svc.record_audit(
        session,
        actor_id=actor.id,
        action="DEVICE_RETURNED",
        entity_type="assignment",
        entity_id=active.id,
        before={"returned_at": None, "holder_id": active.assigned_to_user_id},
        after={
            "returned_at": now,
            "target_status": target_device_status,
            "reason": reason,
        },
    )
    return active


class AssignmentsService:
    def __init__(
        self,
        repo: AssignmentsRepository | None = None,
        users_repo: UsersRepository | None = None,
        logs: LogsService | None = None,
        notifications: NotificationsService | None = None,
        storage: StorageBackend | None = None,
    ) -> None:
        self.repo = repo or AssignmentsRepository()
        self.users_repo = users_repo or UsersRepository()
        self.logs = logs or LogsService()
        self.notifications = notifications or NotificationsService()
        self.storage = storage or get_storage()

    def list_assignments(
        self,
        session: Session,
        current_user: User,
        params: PaginationParams,
        device_id: str | None = None,
        user_id: str | None = None,
        active_only: bool = False,
    ) -> tuple[list[AssignmentOut], PaginationMeta]:
        items, total = self.repo.list_assignments(
            session,
            params,
            is_admin=current_user.role == "ADMIN",
            current_user_id=current_user.id,
            device_id=device_id,
            user_id=user_id,
            active_only=active_only,
        )
        user_ids = {i.assigned_to_user_id for i in items} | {i.assigned_by_user_id for i in items}
        dev_ids = {i.device_id for i in items if i.device_id}
        users_map: dict[str, tuple[str, str]] = {}
        if user_ids:
            u_rows = session.execute(
                select(User.id, User.username, User.full_name).where(User.id.in_(user_ids))
            ).all()
            users_map = {uid: (uname, fname) for uid, uname, fname in u_rows}
        devs_map: dict[str, tuple[str, str]] = {}
        if dev_ids:
            d_rows = session.execute(
                select(Device.id, Device.name, Device.asset_tag).where(Device.id.in_(dev_ids))
            ).all()
            devs_map = {did: (dname, tag) for did, dname, tag in d_rows}

        out: list[AssignmentOut] = []
        for i in items:
            dto = AssignmentOut.model_validate(i)
            to_u = users_map.get(i.assigned_to_user_id)
            if to_u:
                dto.assigned_to_username, dto.assigned_to_full_name = to_u
            by_u = users_map.get(i.assigned_by_user_id)
            if by_u:
                dto.assigned_by_username = by_u[0]
            if i.device_id and i.device_id in devs_map:
                dto.device_name, dto.device_asset_tag = devs_map[i.device_id]
            out.append(dto)

        return out, build_pagination_meta(params.page, params.page_size, total)

    def assign_device(
        self,
        session: Session,
        admin: User,
        data: AssignmentCreate,
        idempotency_key: str | None = None,
    ) -> AssignmentOut:
        req_hash = compute_request_hash(data.model_dump())

        def _tx() -> AssignmentOut:
            # BEGIN IMMEDIATE acquires SQLite write lock upfront so two concurrent assignments serialize cleanly
            with begin_immediate(session):
                cached = get_idempotent_response(
                    session, admin.id, "POST", "/api/v1/assignments", idempotency_key, req_hash
                )
                if cached is not None:
                    return AssignmentOut.model_validate(cached[1]["data"])

                target_user = self.users_repo.get_by_id(session, data.assigned_to_user_id)
                if target_user is None or not target_user.is_active:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Target active user not found")

                now = utc_now()
                # Conditional UPDATE prevents race when 2 admins assign the same device concurrently
                res = session.execute(
                    update(Device)
                    .where(
                        Device.id == data.device_id,
                        Device.status == "IN_STOCK",
                        Device.deleted_at.is_(None),
                    )
                    .values(status="ASSIGNED", version=Device.version + 1, updated_at=now)
                )
                if (res.rowcount or 0) == 0:
                    device = session.get(Device, data.device_id)
                    if device is None or device.deleted_at is not None:
                        raise AppException(404, ErrorCode.NOT_FOUND, "Device not found")
                    raise AppException(
                        409,
                        ErrorCode.DEVICE_ALREADY_ASSIGNED,
                        f"Device is not IN_STOCK (current status: {device.status})",
                    )

                device = session.get(Device, data.device_id)
                assert device is not None
                assignment = Assignment(
                    device_id=device.id,
                    model_id=device.model_id,
                    quantity=1,
                    assigned_to_user_id=target_user.id,
                    assigned_by_user_id=admin.id,
                    assigned_at=now,
                    note=data.note,
                )
                session.add(assignment)
                try:
                    session.flush()
                except IntegrityError as exc:
                    # Fallback guard from partial unique index uq_assignments_active_device
                    raise AppException(
                        409,
                        ErrorCode.DEVICE_ALREADY_ASSIGNED,
                        "Device is already assigned to another user",
                    ) from exc

                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="DEVICE_ASSIGNED",
                    entity_type="assignment",
                    entity_id=assignment.id,
                    after={
                        "device_id": device.id,
                        "assigned_to_user_id": target_user.id,
                    },
                )
                out = AssignmentOut.model_validate(assignment)
                save_idempotent_response(
                    session,
                    admin.id,
                    "POST",
                    "/api/v1/assignments",
                    idempotency_key,
                    req_hash,
                    201,
                    {"success": True, "data": out.model_dump(mode="json")},
                )
                return out

        return run_with_sqlite_retry(_tx)

    def return_device(
        self,
        session: Session,
        admin: User,
        assignment_id: str,
        data: AssignmentReturnRequest,
    ) -> AssignmentOut:
        def _tx() -> AssignmentOut:
            with begin_immediate(session):
                assignment = self.repo.get_assignment_by_id(session, assignment_id)
                if assignment is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Assignment not found")
                if assignment.returned_at is not None:
                    raise AppException(409, ErrorCode.CONFLICT, "Assignment already returned")

                now = utc_now()
                if assignment.device_id:
                    closed = close_active_assignment(
                        session,
                        assignment.device_id,
                        actor=admin,
                        reason=data.note or f"Admin thu hồi thiết bị ({data.target_status})",
                        target_device_status=data.target_status,
                        note=data.note,
                        logs=self.logs,
                        notifications=self.notifications,
                    )
                    assert closed is not None
                    session.refresh(assignment)
                else:
                    return_consumable(
                        session,
                        assignment,
                        actor=admin,
                        at=now,
                        reason=data.note or "Admin thu hồi vật tư tiêu hao",
                        note=data.note,
                        logs=self.logs,
                    )
                return AssignmentOut.model_validate(assignment)

        return run_with_sqlite_retry(_tx)

    def create_handover(
        self,
        session: Session,
        from_user: User,
        *,
        device_id: str,
        to_user_id: str,
        report_type: str = "TRANSFER",
        due_at: datetime | None = None,
        note: str | None,
        filename: str | None,
        content_type: str | None,
        file_bytes: bytes,
        idempotency_key: str | None = None,
    ) -> HandoverReportOut:
        if to_user_id == from_user.id:
            raise AppException(400, ErrorCode.VALIDATION_ERROR, "Cannot hand over device to yourself")

        # Validate and write file OUTSIDE the SQLite write transaction to keep lock duration minimal
        ext, normalized_ct = validate_upload_file(filename, content_type, file_bytes)
        stored_filename, storage_path = self.storage.save(file_bytes, ext, subdir="handovers")

        req_hash = compute_request_hash(
            {
                "device_id": device_id,
                "to_user_id": to_user_id,
                "report_type": report_type,
                "due_at": due_at.isoformat() if due_at else None,
                "note": note,
                "filename": filename,
                "size": len(file_bytes),
            }
        )

        def _tx() -> HandoverReportOut:
            with begin_immediate(session):
                cached = get_idempotent_response(
                    session, from_user.id, "POST", "/api/v1/handovers", idempotency_key, req_hash
                )
                if cached is not None:
                    self.storage.delete(storage_path)
                    return HandoverReportOut.model_validate(cached[1]["data"])

                to_user = self.users_repo.get_by_id(session, to_user_id)
                if to_user is None or not to_user.is_active:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Recipient active user not found")

                pending_report = session.scalar(
                    select(HandoverReport.id).where(
                        HandoverReport.device_id == device_id,
                        HandoverReport.status == "PENDING_CONFIRM",
                    )
                )
                if pending_report is not None:
                    raise AppException(
                        409,
                        ErrorCode.HANDOVER_PENDING_CONFIRM,
                        "Device has a pending handover report awaiting Admin confirmation",
                    )

                active_assignment = self.repo.get_active_assignment_for_device(session, device_id)
                if active_assignment is None or active_assignment.assigned_to_user_id != from_user.id:
                    raise AppException(
                        403,
                        ErrorCode.FORBIDDEN,
                        "You are not the current holder of this device",
                    )

                now = utc_now()
                # 1. Close A's assignment
                _close_assignment_row(session, active_assignment, now)

                # 2. Open B's assignment
                device = session.get(Device, device_id)
                assert device is not None
                new_assignment = Assignment(
                    device_id=device.id,
                    model_id=device.model_id,
                    quantity=1,
                    assigned_to_user_id=to_user.id,
                    assigned_by_user_id=from_user.id,
                    assigned_at=now,
                    note=note,
                )
                session.add(new_assignment)
                session.flush()

                # 3. Create handover report + attachment metadata
                # LOAN (cho mượn) is accepted immediately; TRANSFER (bàn giao) requires Admin confirmation
                is_loan = report_type == "LOAN"
                report = HandoverReport(
                    device_id=device.id,
                    from_user_id=from_user.id,
                    to_user_id=to_user.id,
                    closed_assignment_id=active_assignment.id,
                    new_assignment_id=new_assignment.id,
                    report_type=report_type,
                    due_at=due_at,
                    status="CONFIRMED" if is_loan else "PENDING_CONFIRM",
                    confirmed_at=now if is_loan else None,
                    note=note,
                )
                session.add(report)
                try:
                    session.flush()
                except IntegrityError as exc:
                    raise AppException(
                        409,
                        ErrorCode.HANDOVER_PENDING_CONFIRM,
                        "Device has a pending handover report awaiting Admin confirmation",
                    ) from exc

                attachment = Attachment(
                    handover_report_id=report.id,
                    original_filename=filename or f"handover{ext}",
                    stored_filename=stored_filename,
                    storage_path=storage_path,
                    content_type=normalized_ct,
                    file_size=len(file_bytes),
                    uploaded_by_user_id=from_user.id,
                )
                session.add(attachment)
                session.flush()

                # 4. Audit + Notifications in the same transaction
                self.logs.record_audit(
                    session,
                    actor_id=from_user.id,
                    action="LOAN_CREATED" if is_loan else "HANDOVER_CREATED",
                    entity_type="handover_report",
                    entity_id=report.id,
                    before={"holder_id": from_user.id, "assignment_id": active_assignment.id},
                    after={
                        "holder_id": to_user.id,
                        "assignment_id": new_assignment.id,
                        "report_type": report_type,
                        "status": report.status,
                    },
                )
                if is_loan:
                    self.notifications.create_in_tx(
                        session,
                        recipient_id=to_user.id,
                        notif_type="HANDOVER_CONFIRMED",
                        title="Thiết bị đã được cho mượn",
                        message=f"{from_user.username} đã cho bạn mượn thiết bị {device.asset_tag} (được chấp nhận tự động).",
                        entity_type="handover_report",
                        entity_id=report.id,
                    )
                    self.notifications.notify_admins_in_tx(
                        session,
                        notif_type="HANDOVER_NEW",
                        title="Báo cáo cho mượn thiết bị",
                        message=f"{from_user.username} đã cho {to_user.username} mượn thiết bị {device.asset_tag}.",
                        entity_type="handover_report",
                        entity_id=report.id,
                    )
                else:
                    self.notifications.notify_admins_in_tx(
                        session,
                        notif_type="HANDOVER_NEW",
                        title="Báo cáo bàn giao mới cần xác nhận",
                        message=f"{from_user.username} tạo báo cáo bàn giao thiết bị {device.asset_tag} cho {to_user.username}.",
                        entity_type="handover_report",
                        entity_id=report.id,
                    )

                out = HandoverReportOut.model_validate(report)
                out.attachments = [AttachmentOut.model_validate(attachment)]
                save_idempotent_response(
                    session,
                    from_user.id,
                    "POST",
                    "/api/v1/handovers",
                    idempotency_key,
                    req_hash,
                    201,
                    {"success": True, "data": out.model_dump(mode="json")},
                )
                return out

        try:
            return run_with_sqlite_retry(_tx)
        except Exception:
            self.storage.delete(storage_path)
            raise

    def list_handovers(
        self,
        session: Session,
        current_user: User,
        params: PaginationParams,
        status: str | None = None,
    ) -> tuple[list[HandoverReportOut], PaginationMeta]:
        items, total = self.repo.list_handovers(
            session,
            params,
            is_admin=current_user.role == "ADMIN",
            current_user_id=current_user.id,
            status=status,
        )
        out: list[HandoverReportOut] = []
        for report in items:
            dto = HandoverReportOut.model_validate(report)
            dto.attachments = [
                AttachmentOut.model_validate(a)
                for a in self.repo.get_attachments_for_handover(session, report.id)
            ]
            out.append(dto)
        return out, build_pagination_meta(params.page, params.page_size, total)

    def get_handover(
        self, session: Session, current_user: User, handover_id: str
    ) -> HandoverReportOut:
        report = self.repo.get_handover_by_id(session, handover_id)
        if report is None:
            raise AppException(404, ErrorCode.NOT_FOUND, "Handover report not found")
        if current_user.role != "ADMIN" and current_user.id not in (
            report.from_user_id,
            report.to_user_id,
        ):
            raise AppException(404, ErrorCode.NOT_FOUND, "Handover report not found")
        dto = HandoverReportOut.model_validate(report)
        dto.attachments = [
            AttachmentOut.model_validate(a)
            for a in self.repo.get_attachments_for_handover(session, report.id)
        ]
        return dto

    def confirm_handover(
        self,
        session: Session,
        admin: User,
        handover_id: str,
        data: HandoverConfirmRequest,
    ) -> HandoverReportOut:
        def _tx() -> HandoverReportOut:
            with begin_immediate(session):
                now = utc_now()
                res = session.execute(
                    update(HandoverReport)
                    .where(
                        HandoverReport.id == handover_id,
                        HandoverReport.status == "PENDING_CONFIRM",
                    )
                    .values(
                        status=data.status,
                        confirmed_by_user_id=admin.id,
                        confirmed_at=now,
                        note=data.note if data.note is not None else HandoverReport.note,
                        updated_at=now,
                    )
                )
                if (res.rowcount or 0) == 0:
                    existing = self.repo.get_handover_by_id(session, handover_id)
                    if existing is None:
                        raise AppException(404, ErrorCode.NOT_FOUND, "Handover report not found")
                    raise AppException(
                        409,
                        ErrorCode.HANDOVER_ALREADY_PROCESSED,
                        f"Handover report is already {existing.status}",
                    )

                report = self.repo.get_handover_by_id(session, handover_id)
                assert report is not None

                # If Admin rejects/disputes a TRANSFER handover, revert ownership back to from_user
                # only if B is still the active holder (has not transferred/returned the device)
                if data.status == "DISPUTED" and report.report_type == "TRANSFER":
                    b_assignment = self.repo.get_assignment_by_id(session, report.new_assignment_id)
                    if b_assignment is None or b_assignment.returned_at is not None:
                        raise AppException(
                            409,
                            ErrorCode.CONFLICT,
                            "Device has already been transferred or returned; cannot revert automatically",
                        )
                    _close_assignment_row(session, b_assignment, now)

                    device = session.get(Device, report.device_id)
                    assert device is not None
                    revert_assignment = Assignment(
                        device_id=device.id,
                        model_id=device.model_id,
                        quantity=1,
                        assigned_to_user_id=report.from_user_id,
                        assigned_by_user_id=admin.id,
                        assigned_at=now,
                        note=f"Hoàn tác do Admin không xác nhận báo cáo bàn giao {report.id}",
                    )
                    session.add(revert_assignment)

                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="HANDOVER_DISPUTED_REVERTED" if data.status == "DISPUTED" else "HANDOVER_CONFIRMED",
                    entity_type="handover_report",
                    entity_id=report.id,
                    before={"status": "PENDING_CONFIRM"},
                    after={"status": data.status, "reverted_to": report.from_user_id if data.status == "DISPUTED" else None},
                )

                notif_title = (
                    "Báo cáo bàn giao được chấp thuận"
                    if data.status == "CONFIRMED"
                    else "Báo cáo bàn giao bị từ chối — thiết bị đã trả về"
                )
                notif_msg = (
                    f"Admin {admin.username} đã xác nhận chấp thuận báo cáo bàn giao."
                    if data.status == "CONFIRMED"
                    else f"Admin {admin.username} không xác nhận báo cáo bàn giao. Thiết bị đã được hoàn trả về người giao ban đầu."
                )
                for uid in (report.from_user_id, report.to_user_id):
                    self.notifications.create_in_tx(
                        session,
                        recipient_id=uid,
                        notif_type="HANDOVER_CONFIRMED",
                        title=notif_title,
                        message=notif_msg,
                        entity_type="handover_report",
                        entity_id=report.id,
                    )
                dto = HandoverReportOut.model_validate(report)
                dto.attachments = [
                    AttachmentOut.model_validate(a)
                    for a in self.repo.get_attachments_for_handover(session, report.id)
                ]
                return dto

        return run_with_sqlite_retry(_tx)

    def get_attachment_for_download(
        self, session: Session, current_user: User, attachment_id: str
    ) -> tuple[Attachment, Path]:
        attachment = self.repo.get_attachment_by_id(session, attachment_id)
        if attachment is None:
            raise AppException(404, ErrorCode.NOT_FOUND, "Attachment not found")
        report = self.repo.get_handover_by_id(session, attachment.handover_report_id)
        if report is None:
            raise AppException(404, ErrorCode.NOT_FOUND, "Attachment not found")
        if current_user.role != "ADMIN" and current_user.id not in (
            report.from_user_id,
            report.to_user_id,
        ):
            raise AppException(404, ErrorCode.NOT_FOUND, "Attachment not found")
        path = self.storage.resolve_path(attachment.storage_path)
        return attachment, path
