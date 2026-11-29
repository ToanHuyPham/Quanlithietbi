from __future__ import annotations

from pydantic import BaseModel


class LowStockItemOut(BaseModel):
    model_id: str
    model_name: str
    quantity: int
    min_threshold: int


class DashboardSummaryOut(BaseModel):
    devices_by_status: dict[str, int]
    total_devices: int
    expiring_warranties_30d: int
    pending_requests: int
    approved_requests: int
    pending_handovers: int
    overdue_loans: int
    low_stock_items: list[LowStockItemOut]
