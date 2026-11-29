from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.pagination import PaginationParams
from app.modules.requests.models import Request, RequestItem


class RequestsRepository:
    def get_by_id(self, session: Session, request_id: str) -> Request | None:
        return session.scalar(
            select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
        )

    def get_items(self, session: Session, request_id: str) -> list[RequestItem]:
        return list(
            session.scalars(select(RequestItem).where(RequestItem.request_id == request_id)).all()
        )

    def list_requests(
        self,
        session: Session,
        params: PaginationParams,
        *,
        is_admin: bool,
        current_user_id: str,
        status: str | None = None,
    ) -> tuple[list[Request], int]:
        stmt = select(Request).where(Request.deleted_at.is_(None))
        count_stmt = select(func.count(Request.id)).where(Request.deleted_at.is_(None))

        if not is_admin:
            stmt = stmt.where(Request.requester_id == current_user_id)
            count_stmt = count_stmt.where(Request.requester_id == current_user_id)
        if status:
            stmt = stmt.where(Request.status == status)
            count_stmt = count_stmt.where(Request.status == status)

        # FIFO ordering by default for PENDING/APPROVED/PARTIALLY_FULFILLED queues (keeps original created_at)
        if status in ("PENDING", "APPROVED", "PARTIALLY_FULFILLED") and params.sort_by == "created_at":
            stmt = stmt.order_by(Request.created_at.asc())
        else:
            sort_col = getattr(Request, params.sort_by, Request.created_at)
            stmt = stmt.order_by(
                sort_col.asc() if params.sort_order == "asc" else sort_col.desc()
            )

        stmt = stmt.offset((params.page - 1) * params.page_size).limit(params.page_size)
        total = session.scalar(count_stmt) or 0
        items = list(session.scalars(stmt).all())
        return items, total
