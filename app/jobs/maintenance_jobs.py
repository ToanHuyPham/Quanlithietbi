from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, or_, select

from app.core.config import get_settings
from app.core.database import SessionLocal, begin_immediate, run_with_sqlite_retry, utc_now
from app.core.idempotency_model import IdempotencyKey
from app.modules.assignments.models import Assignment, HandoverReport
from app.modules.auth.models import LoginAttempt, RefreshToken
from app.modules.devices.models import Device
from app.modules.notifications.service import NotificationsService


def check_overdue_loans() -> int:
    """Checks active LOAN handover reports past their due_at and sends deduplicated reminders
    to both the borrower and active ADMINs.
    """
    now = utc_now()
    notif_service = NotificationsService()

    with SessionLocal() as session:
        def _tx() -> int:
            created = 0
            with begin_immediate(session):
                rows = session.execute(
                    select(HandoverReport, Device)
                    .join(Assignment, Assignment.id == HandoverReport.new_assignment_id)
                    .join(Device, Device.id == HandoverReport.device_id)
                    .where(
                        HandoverReport.report_type == "LOAN",
                        HandoverReport.due_at.is_not(None),
                        HandoverReport.due_at < now,
                        Assignment.returned_at.is_(None),
                    )
                ).all()

                for report, device in rows:
                    dedup_key = f"loan_overdue:{report.id}"
                    n = notif_service.create_in_tx(
                        session,
                        recipient_id=report.to_user_id,
                        notif_type="HANDOVER_CONFIRMED",
                        title="Thiết bị mượn đã quá hạn trả",
                        message=f"Thiết bị {device.name} ({device.asset_tag}) đã quá hạn trả ({report.due_at.date().isoformat()}). Vui lòng hoàn trả.",
                        entity_type="handover_report",
                        entity_id=report.id,
                        dedup_key=dedup_key,
                    )
                    if n is not None:
                        created += 1

                    created += notif_service.notify_admins_in_tx(
                        session,
                        notif_type="HANDOVER_NEW",
                        title="Cảnh báo thiết bị cho mượn quá hạn",
                        message=f"Thiết bị {device.name} ({device.asset_tag}) đã quá hạn trả từ {report.due_at.date().isoformat()}.",
                        entity_type="handover_report",
                        entity_id=report.id,
                        dedup_key=dedup_key,
                    )
            return created

        return run_with_sqlite_retry(_tx)


def cleanup_expired_records() -> dict[str, int]:
    """Removes expired idempotency keys, old revoked/expired refresh tokens, and stale login attempts."""
    now = utc_now()
    revoked_cutoff = now - timedelta(days=7)
    attempt_cutoff = now - timedelta(days=1)

    with SessionLocal() as session:
        def _tx() -> dict[str, int]:
            with begin_immediate(session):
                idem_res = session.execute(
                    delete(IdempotencyKey).where(IdempotencyKey.expires_at <= now)
                )
                tok_res = session.execute(
                    delete(RefreshToken).where(
                        or_(
                            RefreshToken.expires_at <= now,
                            RefreshToken.revoked_at <= revoked_cutoff,
                        )
                    )
                )
                att_res = session.execute(
                    delete(LoginAttempt).where(
                        LoginAttempt.window_started_at <= attempt_cutoff,
                        or_(
                            LoginAttempt.locked_until.is_(None),
                            LoginAttempt.locked_until <= now,
                        ),
                    )
                )
                return {
                    "idempotency_keys": idem_res.rowcount or 0,
                    "refresh_tokens": tok_res.rowcount or 0,
                    "login_attempts": att_res.rowcount or 0,
                }

        return run_with_sqlite_retry(_tx)


def check_pending_handovers_too_long() -> int:
    """Reminds active ADMINs about PENDING_CONFIRM handover reports older than
    HANDOVER_PENDING_ALERT_DAYS. Never auto-approves or auto-rejects.
    """
    now = utc_now()
    alert_days = get_settings().HANDOVER_PENDING_ALERT_DAYS
    cutoff = now - timedelta(days=alert_days)
    today_str = now.date().isoformat()
    notif_service = NotificationsService()

    with SessionLocal() as session:
        def _tx() -> int:
            created = 0
            with begin_immediate(session):
                rows = session.execute(
                    select(HandoverReport, Device)
                    .join(Device, Device.id == HandoverReport.device_id)
                    .where(
                        HandoverReport.status == "PENDING_CONFIRM",
                        HandoverReport.created_at < cutoff,
                    )
                ).all()

                for report, device in rows:
                    dedup_key = f"handover_pending:{report.id}:{today_str}"
                    created += notif_service.notify_admins_in_tx(
                        session,
                        notif_type="HANDOVER_NEW",
                        title="Biên bản bàn giao chờ xác nhận quá lâu",
                        message=(
                            f"Biên bản bàn giao thiết bị {device.name} ({device.asset_tag}) "
                            f"đã ở trạng thái PENDING_CONFIRM quá {alert_days} ngày."
                        ),
                        entity_type="handover_report",
                        entity_id=report.id,
                        dedup_key=dedup_key,
                    )
            return created

        return run_with_sqlite_retry(_tx)
