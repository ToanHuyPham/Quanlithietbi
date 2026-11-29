from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.modules.assignments.models import Assignment, HandoverReport
from app.modules.dashboard.schemas import DashboardSummaryOut, LowStockItemOut
from app.modules.devices.models import Device, DeviceModel, StockItem
from app.modules.requests.models import Request


class DashboardService:
    def get_summary(self, session: Session) -> DashboardSummaryOut:
        now = utc_now()
        rows = session.execute(
            select(Device.status, func.count(Device.id))
            .where(Device.deleted_at.is_(None))
            .group_by(Device.status)
        ).all()
        devices_by_status = {status: int(cnt) for status, cnt in rows}
        total_devices = sum(devices_by_status.values())

        expiring_30d = (
            session.scalar(
                select(func.count(Device.id)).where(
                    Device.deleted_at.is_(None),
                    Device.status.notin_(["LOST", "RETIRED"]),
                    Device.warranty_expire_at.is_not(None),
                    Device.warranty_expire_at >= now,
                    Device.warranty_expire_at <= now + timedelta(days=30),
                )
            )
            or 0
        )

        pending_requests = (
            session.scalar(
                select(func.count(Request.id)).where(
                    Request.deleted_at.is_(None), Request.status == "PENDING"
                )
            )
            or 0
        )
        approved_requests = (
            session.scalar(
                select(func.count(Request.id)).where(
                    Request.deleted_at.is_(None), Request.status == "APPROVED"
                )
            )
            or 0
        )
        pending_handovers = (
            session.scalar(
                select(func.count(HandoverReport.id)).where(
                    HandoverReport.status == "PENDING_CONFIRM"
                )
            )
            or 0
        )
        overdue_loans = (
            session.scalar(
                select(func.count(HandoverReport.id))
                .join(Assignment, Assignment.id == HandoverReport.new_assignment_id)
                .where(
                    HandoverReport.report_type == "LOAN",
                    HandoverReport.due_at.is_not(None),
                    HandoverReport.due_at < now,
                    Assignment.returned_at.is_(None),
                )
            )
            or 0
        )

        low_stock_rows = session.execute(
            select(DeviceModel.id, DeviceModel.name, StockItem.quantity, StockItem.min_threshold)
            .join(StockItem, StockItem.model_id == DeviceModel.id)
            .where(
                DeviceModel.deleted_at.is_(None),
                StockItem.quantity <= StockItem.min_threshold,
            )
        ).all()
        low_stock_items = [
            LowStockItemOut(
                model_id=mid, model_name=mname, quantity=qty, min_threshold=thresh
            )
            for mid, mname, qty, thresh in low_stock_rows
        ]

        return DashboardSummaryOut(
            devices_by_status=devices_by_status,
            total_devices=total_devices,
            expiring_warranties_30d=int(expiring_30d),
            pending_requests=int(pending_requests),
            approved_requests=int(approved_requests),
            pending_handovers=int(pending_handovers),
            overdue_loans=int(overdue_loans),
            low_stock_items=low_stock_items,
        )
