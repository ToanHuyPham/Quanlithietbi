from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.pagination import PaginationParams
from app.modules.notifications.models import Notification
from app.modules.users.models import User


class NotificationsRepository:
    def list_for_user(
        self,
        session: Session,
        user_id: str,
        params: PaginationParams,
        is_read: bool | None = None,
    ) -> tuple[list[Notification], int]:
        stmt = select(Notification).where(Notification.recipient_id == user_id)
        count_stmt = select(func.count(Notification.id)).where(
            Notification.recipient_id == user_id
        )
        if is_read is not None:
            stmt = stmt.where(Notification.is_read.is_(is_read))
            count_stmt = count_stmt.where(Notification.is_read.is_(is_read))

        stmt = stmt.order_by(Notification.created_at.desc())
        stmt = stmt.offset((params.page - 1) * params.page_size).limit(params.page_size)
        total = session.scalar(count_stmt) or 0
        items = list(session.scalars(stmt).all())
        return items, total

    def count_unread(self, session: Session, user_id: str) -> int:
        return (
            session.scalar(
                select(func.count(Notification.id)).where(
                    Notification.recipient_id == user_id,
                    Notification.is_read.is_(False),
                )
            )
            or 0
        )

    def get_by_id_for_user(
        self, session: Session, notification_id: str, user_id: str
    ) -> Notification | None:
        return session.scalar(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.recipient_id == user_id,
            )
        )

    def mark_all_read(self, session: Session, user_id: str) -> int:
        now = utc_now()
        res = session.execute(
            update(Notification)
            .where(Notification.recipient_id == user_id, Notification.is_read.is_(False))
            .values(is_read=True, read_at=now, updated_at=now)
        )
        return res.rowcount or 0

    def get_active_admin_ids(self, session: Session) -> list[str]:
        return list(
            session.scalars(
                select(User.id).where(
                    User.role == "ADMIN",
                    User.is_active.is_(True),
                    User.deleted_at.is_(None),
                )
            ).all()
        )
