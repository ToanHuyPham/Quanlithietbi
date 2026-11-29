from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.pagination import PaginationParams
from app.modules.assignments.models import Assignment, Attachment, HandoverReport


class AssignmentsRepository:
    def get_assignment_by_id(self, session: Session, assignment_id: str) -> Assignment | None:
        return session.scalar(select(Assignment).where(Assignment.id == assignment_id))

    def get_active_assignment_for_device(
        self, session: Session, device_id: str
    ) -> Assignment | None:
        return session.scalar(
            select(Assignment).where(
                Assignment.device_id == device_id,
                Assignment.returned_at.is_(None),
            )
        )

    def list_assignments(
        self,
        session: Session,
        params: PaginationParams,
        *,
        is_admin: bool,
        current_user_id: str,
        device_id: str | None = None,
        user_id: str | None = None,
        active_only: bool = False,
    ) -> tuple[list[Assignment], int]:
        stmt = select(Assignment)
        count_stmt = select(func.count(Assignment.id))

        conditions = []
        if not is_admin:
            conditions.append(
                or_(
                    Assignment.assigned_to_user_id == current_user_id,
                    Assignment.assigned_by_user_id == current_user_id,
                )
            )
        if device_id:
            conditions.append(Assignment.device_id == device_id)
        if user_id and is_admin:
            conditions.append(
                or_(
                    Assignment.assigned_to_user_id == user_id,
                    Assignment.assigned_by_user_id == user_id,
                )
            )
        if active_only:
            conditions.append(Assignment.returned_at.is_(None))

        if conditions:
            stmt = stmt.where(*conditions)
            count_stmt = count_stmt.where(*conditions)

        stmt = stmt.order_by(Assignment.assigned_at.desc())
        stmt = stmt.offset((params.page - 1) * params.page_size).limit(params.page_size)
        total = session.scalar(count_stmt) or 0
        items = list(session.scalars(stmt).all())
        return items, total

    def get_handover_by_id(self, session: Session, handover_id: str) -> HandoverReport | None:
        return session.scalar(select(HandoverReport).where(HandoverReport.id == handover_id))

    def get_attachments_for_handover(
        self, session: Session, handover_id: str
    ) -> list[Attachment]:
        return list(
            session.scalars(
                select(Attachment).where(Attachment.handover_report_id == handover_id)
            ).all()
        )

    def get_attachment_by_id(self, session: Session, attachment_id: str) -> Attachment | None:
        return session.scalar(select(Attachment).where(Attachment.id == attachment_id))

    def list_handovers(
        self,
        session: Session,
        params: PaginationParams,
        *,
        is_admin: bool,
        current_user_id: str,
        status: str | None = None,
    ) -> tuple[list[HandoverReport], int]:
        stmt = select(HandoverReport)
        count_stmt = select(func.count(HandoverReport.id))
        conditions = []
        if not is_admin:
            conditions.append(
                or_(
                    HandoverReport.from_user_id == current_user_id,
                    HandoverReport.to_user_id == current_user_id,
                )
            )
        if status:
            conditions.append(HandoverReport.status == status)
        if conditions:
            stmt = stmt.where(*conditions)
            count_stmt = count_stmt.where(*conditions)

        stmt = stmt.order_by(HandoverReport.created_at.desc())
        stmt = stmt.offset((params.page - 1) * params.page_size).limit(params.page_size)
        total = session.scalar(count_stmt) or 0
        items = list(session.scalars(stmt).all())
        return items, total
