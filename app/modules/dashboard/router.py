from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import get_db, require_admin
from app.core.responses import ApiResponse, ok
from app.modules.dashboard.schemas import DashboardSummaryOut
from app.modules.dashboard.service import DashboardService
from app.modules.users.models import User

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])
_service = DashboardService()


@router.get("/summary", response_model=ApiResponse[DashboardSummaryOut])
def get_dashboard_summary(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.get_summary(db))
