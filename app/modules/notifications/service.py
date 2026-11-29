from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import begin_immediate, run_with_sqlite_retry, utc_now
from app.core.exceptions import AppException, ErrorCode
from app.core.pagination import PaginationParams, build_pagination_meta
from app.core.responses import PaginationMeta
from app.modules.notifications.models import Notification
from app.modules.notifications.repository import NotificationsRepository
from app.modules.notifications.schemas import NotificationOut


class NotificationsService:
    def __init__(self, repo: NotificationsRepository | None = None) -> None:
        self.repo = repo or NotificationsRepository()

    def create_in_tx(
        self,
        session: Session,
        *,
        recipient_id: str,
        notif_type: str,
        title: str,
        message: str,
        entity_type: str | None = None,
        entity_id: str | None = None,
        dedup_key: str | None = None,
    ) -> Notification | None:
        if dedup_key is not None:
            exists = session.scalar(
                select(Notification.id).where(
                    Notification.recipient_id == recipient_id,
                    Notification.dedup_key == dedup_key,
                )
            )
            if exists is not None:
                return None

        notif = Notification(
            recipient_id=recipient_id,
            type=notif_type,
            title=title,
            message=message,
            entity_type=entity_type,
            entity_id=entity_id,
            dedup_key=dedup_key,
        )
        session.add(notif)
        return notif

    def notify_admins_in_tx(
        self,
        session: Session,
        *,
        notif_type: str,
        title: str,
        message: str,
        entity_type: str | None = None,
        entity_id: str | None = None,
        dedup_key: str | None = None,
    ) -> int:
        admin_ids = self.repo.get_active_admin_ids(session)
        created = 0
        for admin_id in admin_ids:
            n = self.create_in_tx(
                session,
                recipient_id=admin_id,
                notif_type=notif_type,
                title=title,
                message=message,
                entity_type=entity_type,
                entity_id=entity_id,
                dedup_key=dedup_key,
            )
            if n is not None:
                created += 1
        return created

    def list_notifications(
        self,
        session: Session,
        user_id: str,
        params: PaginationParams,
        is_read: bool | None = None,
    ) -> tuple[list[NotificationOut], PaginationMeta]:
        items, total = self.repo.list_for_user(session, user_id, params, is_read=is_read)
        return (
            [NotificationOut.model_validate(i) for i in items],
            build_pagination_meta(params.page, params.page_size, total),
        )

    def unread_count(self, session: Session, user_id: str) -> int:
        return self.repo.count_unread(session, user_id)

    def mark_read(self, session: Session, user_id: str, notification_id: str) -> NotificationOut:
        def _tx() -> NotificationOut:
            with begin_immediate(session):
                notif = self.repo.get_by_id_for_user(session, notification_id, user_id)
                if notif is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Notification not found")
                if not notif.is_read:
                    notif.is_read = True
                    notif.read_at = utc_now()
                return NotificationOut.model_validate(notif)

        return run_with_sqlite_retry(_tx)

    def mark_all_read(self, session: Session, user_id: str) -> int:
        def _tx() -> int:
            with begin_immediate(session):
                return self.repo.mark_all_read(session, user_id)

        return run_with_sqlite_retry(_tx)
