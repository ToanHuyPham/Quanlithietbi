from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal, begin_immediate, run_with_sqlite_retry, utc_now
from app.modules.devices.models import Device
from app.modules.notifications.service import NotificationsService

logger = logging.getLogger("it_assets.warranty_job")


def check_expiring_warranties() -> int:
    """Checks devices whose warranty expires within configured milestones (e.g. 90, 30, 7 days)
    and creates deduplicated notifications for all active ADMINs.

    Note on single-process limitation:
    APScheduler runs in-process without a distributed lock. When scaling horizontally to multiple
    app instances, extract this job into a dedicated worker or acquire a Redis/PostgreSQL advisory
    lock before executing.
    """
    settings = get_settings()
    now = utc_now()
    milestones = settings.warranty_alert_days_list
    notif_service = NotificationsService()
    created_total = 0

    with SessionLocal() as session:
        def _tx() -> int:
            nonlocal created_total
            created_total = 0
            with begin_immediate(session):
                for days in milestones:
                    cutoff = now + timedelta(days=days)
                    devices = list(
                        session.scalars(
                            select(Device).where(
                                Device.deleted_at.is_(None),
                                Device.status.notin_(["LOST", "RETIRED"]),
                                Device.warranty_expire_at.is_not(None),
                                Device.warranty_expire_at >= now,
                                Device.warranty_expire_at <= cutoff,
                            )
                        ).all()
                    )
                    for device in devices:
                        dedup_key = f"warranty:{device.id}:{days}"
                        created_total += notif_service.notify_admins_in_tx(
                            session,
                            notif_type="WARRANTY_EXPIRY",
                            title=f"Warranty expiring within {days} days",
                            message=f"Device {device.name} ({device.asset_tag}) warranty expires on {device.warranty_expire_at.date().isoformat()}.",
                            entity_type="device",
                            entity_id=device.id,
                            dedup_key=dedup_key,
                        )
            return created_total

        return run_with_sqlite_retry(_tx)
