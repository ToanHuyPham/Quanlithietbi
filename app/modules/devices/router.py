from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_db, require_admin, require_verified_user
from app.core.pagination import PaginationParams, get_pagination_params
from app.core.responses import ApiResponse, ok
from app.modules.devices.schemas import (
    CategoryCreate,
    CategoryOut,
    DeviceAdminOut,
    DeviceCreate,
    DeviceModelCreate,
    DeviceModelOut,
    DeviceModelUpdate,
    DeviceStatusUpdate,
    DeviceUpdate,
    DeviceUserOut,
    StockAdjustRequest,
    StockItemOut,
    StockMovementOut,
)
from app.modules.devices.service import DevicesService
from app.modules.users.models import User

router = APIRouter(tags=["Devices"])
_service = DevicesService()


@router.get("/categories", response_model=ApiResponse[list[CategoryOut]])
def list_categories(
    kind: str | None = Query(None),
    _user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.list_categories(db, kind=kind))


@router.post("/categories", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[CategoryOut])
def create_category(
    payload: CategoryCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.create_category(db, admin, payload))


@router.get("/device-models", response_model=ApiResponse[list[DeviceModelOut]])
def list_models(
    category_id: str | None = Query(None),
    kind: str | None = Query(None),
    _user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.list_models(db, category_id=category_id, kind=kind))


@router.post(
    "/device-models", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[DeviceModelOut]
)
def create_model(
    payload: DeviceModelCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.create_model(db, admin, payload))


@router.patch("/device-models/{model_id}", response_model=ApiResponse[DeviceModelOut])
def update_model(
    model_id: str,
    payload: DeviceModelUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.update_model(db, admin, model_id, payload))


@router.post("/device-models/{model_id}/stock/adjust", response_model=ApiResponse[StockItemOut])
def adjust_stock(
    model_id: str,
    payload: StockAdjustRequest,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.adjust_stock(db, admin, model_id, payload, idempotency_key=idempotency_key))


@router.get(
    "/device-models/{model_id}/stock/movements",
    response_model=ApiResponse[list[StockMovementOut]],
)
def list_stock_movements(
    model_id: str,
    params: PaginationParams = Depends(get_pagination_params),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    items, meta = _service.list_stock_movements(db, model_id, params)
    return ok(items, meta)


@router.get("/devices", response_model=ApiResponse[list[DeviceAdminOut] | list[DeviceUserOut]])
def list_devices(
    params: PaginationParams = Depends(get_pagination_params),
    device_status: str | None = Query(None, alias="status"),
    unassigned_only: bool = Query(
        False, description="True: chỉ lấy các thiết bị chưa bàn giao cho ai (IN_STOCK)"
    ),
    model_id: str | None = Query(None),
    search: str | None = Query(None, min_length=1, max_length=100),
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    items, meta = _service.list_devices(
        db,
        user,
        params,
        status=device_status,
        model_id=model_id,
        search=search,
        unassigned_only=unassigned_only,
    )
    return ok(items, meta)


@router.post(
    "/devices",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiResponse[DeviceAdminOut | list[DeviceAdminOut]],
)
def create_device(
    payload: DeviceCreate,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.create_device(db, admin, payload, idempotency_key=idempotency_key))


@router.get("/devices/{device_id}", response_model=ApiResponse[DeviceAdminOut | DeviceUserOut])
def get_device(
    device_id: str,
    user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.get_device(db, user, device_id))


@router.patch("/devices/{device_id}", response_model=ApiResponse[DeviceAdminOut])
def update_device(
    device_id: str,
    payload: DeviceUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.update_device(db, admin, device_id, payload))


@router.patch("/devices/{device_id}/status", response_model=ApiResponse[DeviceAdminOut])
def change_device_status(
    device_id: str,
    payload: DeviceStatusUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.change_device_status(db, admin, device_id, payload))


@router.delete("/devices/{device_id}", response_model=ApiResponse[dict])
def delete_device(
    device_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _service.delete_device(db, admin, device_id)
    return ok({"deleted": True})
