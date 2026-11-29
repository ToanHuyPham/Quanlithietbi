from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import begin_immediate, run_with_sqlite_retry, utc_now
from app.core.exceptions import AppException, ErrorCode
from app.core.idempotency import (
    compute_request_hash,
    get_idempotent_response,
    save_idempotent_response,
)
from app.core.pagination import PaginationParams, build_pagination_meta
from app.core.responses import PaginationMeta
from app.modules.assignments.models import Assignment
from app.modules.devices.models import Category, Device, DeviceModel, StockItem, StockMovement
from app.modules.devices.repository import DevicesRepository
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
from app.modules.logs.service import LogsService
from app.modules.users.models import User

ALLOWED_DEVICE_TRANSITIONS: dict[str, set[str]] = {
    "IN_STOCK": {"ASSIGNED"},
    "ASSIGNED": {"IN_STOCK", "REPAIRING", "LOST", "RETIRED"},
    "REPAIRING": {"IN_STOCK", "RETIRED"},
    "LOST": set(),
    "RETIRED": set(),
}


class DevicesService:
    def __init__(
        self,
        repo: DevicesRepository | None = None,
        logs: LogsService | None = None,
    ) -> None:
        self.repo = repo or DevicesRepository()
        self.logs = logs or LogsService()

    def list_categories(self, session: Session, kind: str | None = None) -> list[CategoryOut]:
        return [CategoryOut.model_validate(c) for c in self.repo.list_categories(session, kind)]

    def create_category(self, session: Session, admin: User, data: CategoryCreate) -> CategoryOut:
        def _tx() -> CategoryOut:
            with begin_immediate(session):
                cat = Category(name=data.name, kind=data.kind)
                session.add(cat)
                try:
                    session.flush()
                except IntegrityError as exc:
                    raise AppException(409, ErrorCode.CONFLICT, "Category name already exists") from exc
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="CATEGORY_CREATED",
                    entity_type="category",
                    entity_id=cat.id,
                    after={"name": cat.name, "kind": cat.kind},
                )
                return CategoryOut.model_validate(cat)

        return run_with_sqlite_retry(_tx)

    def list_models(
        self, session: Session, category_id: str | None = None, kind: str | None = None
    ) -> list[DeviceModelOut]:
        stmt = (
            select(DeviceModel, Category.kind, StockItem.quantity, StockItem.version)
            .join(Category, Category.id == DeviceModel.category_id)
            .outerjoin(StockItem, StockItem.model_id == DeviceModel.id)
            .where(DeviceModel.deleted_at.is_(None), Category.deleted_at.is_(None))
        )
        if category_id:
            stmt = stmt.where(DeviceModel.category_id == category_id)
        if kind:
            stmt = stmt.where(Category.kind == kind)
        rows = session.execute(stmt.order_by(DeviceModel.name.asc())).all()
        result: list[DeviceModelOut] = []
        for model, cat_kind, qty, stk_ver in rows:
            out = DeviceModelOut.model_validate(model)
            out.kind = cat_kind
            out.stock_quantity = qty
            out.stock_version = stk_ver
            result.append(out)
        return result

    def create_model(
        self, session: Session, admin: User, data: DeviceModelCreate
    ) -> DeviceModelOut:
        def _tx() -> DeviceModelOut:
            with begin_immediate(session):
                cat = self.repo.get_category_by_id(session, data.category_id)
                if cat is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Category not found")

                model = DeviceModel(
                    category_id=cat.id,
                    name=data.name,
                    brand=data.brand,
                    model_code=data.model_code,
                    specs_json=data.specs_json,
                )
                session.add(model)
                try:
                    session.flush()
                except IntegrityError as exc:
                    raise AppException(409, ErrorCode.CONFLICT, "Model code already exists") from exc

                stock_qty: int | None = None
                stock_ver: int | None = None
                if cat.kind == "CONSUMABLE":
                    stock = StockItem(
                        model_id=model.id,
                        quantity=data.initial_stock,
                        min_threshold=data.min_threshold,
                    )
                    session.add(stock)
                    session.flush()
                    stock_qty = stock.quantity
                    stock_ver = stock.version

                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="MODEL_CREATED",
                    entity_type="device_model",
                    entity_id=model.id,
                    after={"model_code": model.model_code, "kind": cat.kind},
                )
                out = DeviceModelOut.model_validate(model)
                out.kind = cat.kind
                out.stock_quantity = stock_qty
                out.stock_version = stock_ver
                return out

        return run_with_sqlite_retry(_tx)

    def update_model(
        self, session: Session, admin: User, model_id: str, data: DeviceModelUpdate
    ) -> DeviceModelOut:
        def _tx() -> DeviceModelOut:
            with begin_immediate(session):
                model = self.repo.get_model_by_id(session, model_id)
                if model is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Device model not found")
                before = {"name": model.name, "brand": model.brand}
                if data.name is not None:
                    model.name = data.name
                if data.brand is not None:
                    model.brand = data.brand
                if data.specs_json is not None:
                    model.specs_json = data.specs_json
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="MODEL_UPDATED",
                    entity_type="device_model",
                    entity_id=model.id,
                    before=before,
                    after={"name": model.name, "brand": model.brand},
                )
                return DeviceModelOut.model_validate(model)

        return run_with_sqlite_retry(_tx)

    def adjust_stock(
        self,
        session: Session,
        admin: User,
        model_id: str,
        data: StockAdjustRequest,
        idempotency_key: str | None = None,
    ) -> StockItemOut:
        path = f"/api/v1/device-models/{model_id}/stock/adjust"
        req_hash = compute_request_hash(data.model_dump())

        def _tx() -> StockItemOut:
            with begin_immediate(session):
                cached = get_idempotent_response(
                    session, admin.id, "POST", path, idempotency_key, req_hash
                )
                if cached is not None:
                    return StockItemOut.model_validate(cached[1]["data"])

                stock = self.repo.get_stock_by_model(session, model_id)
                if stock is None:
                    raise AppException(
                        404, ErrorCode.NOT_FOUND, "Stock item not found for this model"
                    )

                before_qty = stock.quantity
                if data.delta < 0 and stock.quantity < -data.delta:
                    raise AppException(409, ErrorCode.OUT_OF_STOCK, "Insufficient stock quantity")

                updated = self.repo.adjust_stock_atomic(
                    session, model_id, data.delta, data.version
                )
                if updated == 0:
                    raise AppException(
                        409,
                        ErrorCode.OPTIMISTIC_LOCK_CONFLICT,
                        "Stock was modified concurrently or insufficient quantity",
                    )

                session.expire(stock)
                refreshed = self.repo.get_stock_by_model(session, model_id)
                assert refreshed is not None
                session.add(
                    StockMovement(
                        model_id=model_id,
                        movement_type="IMPORT" if data.delta > 0 else "EXPORT",
                        quantity_delta=data.delta,
                        quantity_after=refreshed.quantity,
                        actor_id=admin.id,
                        reference_type="manual",
                        note=data.reason,
                    )
                )
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="STOCK_ADJUSTED",
                    entity_type="stock_item",
                    entity_id=refreshed.id,
                    before={"quantity": before_qty},
                    after={"quantity": refreshed.quantity, "delta": data.delta, "reason": data.reason},
                )
                out = StockItemOut.model_validate(refreshed)
                save_idempotent_response(
                    session,
                    admin.id,
                    "POST",
                    path,
                    idempotency_key,
                    req_hash,
                    200,
                    {"success": True, "data": out.model_dump(mode="json")},
                )
                return out

        return run_with_sqlite_retry(_tx)

    def list_stock_movements(
        self, session: Session, model_id: str, params: PaginationParams
    ) -> tuple[list[StockMovementOut], PaginationMeta]:
        from sqlalchemy import func as sa_func

        total = (
            session.scalar(
                select(sa_func.count(StockMovement.id)).where(StockMovement.model_id == model_id)
            )
            or 0
        )
        rows = list(
            session.scalars(
                select(StockMovement)
                .where(StockMovement.model_id == model_id)
                .order_by(StockMovement.created_at.desc())
                .offset((params.page - 1) * params.page_size)
                .limit(params.page_size)
            ).all()
        )
        return (
            [StockMovementOut.model_validate(r) for r in rows],
            build_pagination_meta(params.page, params.page_size, total),
        )

    def list_devices(
        self,
        session: Session,
        current_user: User,
        params: PaginationParams,
        status: str | None = None,
        model_id: str | None = None,
        search: str | None = None,
        unassigned_only: bool = False,
    ) -> tuple[list[DeviceAdminOut] | list[DeviceUserOut], PaginationMeta]:
        items, total = self.repo.list_devices(
            session,
            current_user,
            params,
            status=status,
            model_id=model_id,
            search=search,
            unassigned_only=unassigned_only,
        )
        if current_user.role == "ADMIN":
            device_ids = [d.id for d in items]
            holders: dict[str, tuple[str, str, str]] = {}
            if device_ids:
                rows = session.execute(
                    select(
                        Assignment.device_id,
                        User.id,
                        User.username,
                        User.full_name,
                    )
                    .join(User, User.id == Assignment.assigned_to_user_id)
                    .where(
                        Assignment.device_id.in_(device_ids),
                        Assignment.returned_at.is_(None),
                    )
                ).all()
                holders = {
                    dev_id: (uid, uname, fname)
                    for dev_id, uid, uname, fname in rows
                    if dev_id
                }

            out_items: list[DeviceAdminOut] = []
            for d in items:
                dto = DeviceAdminOut.model_validate(d)
                holder = holders.get(d.id)
                if holder:
                    dto.current_holder_id, dto.current_holder_username, dto.current_holder_full_name = holder
                out_items.append(dto)
            return out_items, build_pagination_meta(params.page, params.page_size, total)

        return (
            [DeviceUserOut.model_validate(d) for d in items],
            build_pagination_meta(params.page, params.page_size, total),
        )

    def get_device(
        self, session: Session, current_user: User, device_id: str
    ) -> DeviceAdminOut | DeviceUserOut:
        # Return 404 (not 403) so USER cannot probe device IDs held by others
        device = self.repo.get_visible_device_by_id(session, current_user, device_id)
        if device is None:
            raise AppException(404, ErrorCode.NOT_FOUND, "Device not found")

        if current_user.role == "ADMIN":
            active_assignment = self.repo.get_active_assignment_for_device(session, device.id)
            dto = DeviceAdminOut.model_validate(device)
            if active_assignment:
                holder = session.get(User, active_assignment.assigned_to_user_id)
                dto.current_holder_id = active_assignment.assigned_to_user_id
                if holder:
                    dto.current_holder_username = holder.username
                    dto.current_holder_full_name = holder.full_name
            return dto

        return DeviceUserOut.model_validate(device)

    def _resolve_or_create_default_asset_model(self, session: Session) -> DeviceModel:
        default_model = session.scalar(
            select(DeviceModel).where(
                DeviceModel.model_code == "GENERAL-ASSET",
                DeviceModel.deleted_at.is_(None),
            )
        )
        if default_model is not None:
            return default_model

        default_cat = session.scalar(
            select(Category).where(
                Category.kind == "ASSET",
                Category.deleted_at.is_(None),
            )
        )
        if default_cat is None:
            default_cat = Category(name="General", kind="ASSET")
            session.add(default_cat)
            session.flush()

        default_model = DeviceModel(
            category_id=default_cat.id,
            name="General IT Asset",
            brand="Generic",
            model_code="GENERAL-ASSET",
        )
        session.add(default_model)
        session.flush()
        return default_model

    def create_device(
        self,
        session: Session,
        admin: User,
        data: DeviceCreate,
        idempotency_key: str | None = None,
    ) -> DeviceAdminOut | list[DeviceAdminOut]:
        req_hash = compute_request_hash(data.model_dump(mode="json"))

        def _tx() -> DeviceAdminOut | list[DeviceAdminOut]:
            with begin_immediate(session):
                cached = get_idempotent_response(
                    session, admin.id, "POST", "/api/v1/devices", idempotency_key, req_hash
                )
                if cached is not None:
                    raw = cached[1]["data"]
                    if isinstance(raw, list):
                        return [DeviceAdminOut.model_validate(item) for item in raw]
                    return DeviceAdminOut.model_validate(raw)

                if data.model_id:
                    model = self.repo.get_model_by_id(session, data.model_id)
                    if model is None:
                        raise AppException(404, ErrorCode.NOT_FOUND, "Device model not found")
                    cat = self.repo.get_category_by_id(session, model.category_id)
                    if cat is None or cat.kind != "ASSET":
                        raise AppException(
                            400,
                            ErrorCode.VALIDATION_ERROR,
                            "Individual devices must belong to an ASSET category",
                        )
                else:
                    model = self._resolve_or_create_default_asset_model(session)

                created_devices: list[Device] = []
                for idx in range(data.quantity):
                    suffix = f"-{idx + 1}" if data.quantity > 1 else ""
                    dev_name = f"{data.name} #{idx + 1}" if data.quantity > 1 else data.name
                    device = Device(
                        model_id=model.id,
                        name=dev_name,
                        asset_tag=f"{data.asset_tag}{suffix}",
                        serial_number=f"{data.serial_number}{suffix}",
                        status="IN_STOCK",
                        location=data.location,
                        warranty_expire_at=data.warranty_expire_at,
                        purchase_price=data.purchase_price,
                        supplier=data.supplier,
                    )
                    session.add(device)
                    created_devices.append(device)

                try:
                    session.flush()
                except IntegrityError as exc:
                    raise AppException(
                        409, ErrorCode.CONFLICT, "asset_tag or serial_number already exists"
                    ) from exc

                for device in created_devices:
                    self.logs.record_audit(
                        session,
                        actor_id=admin.id,
                        action="DEVICE_CREATED",
                        entity_type="device",
                        entity_id=device.id,
                        after={"asset_tag": device.asset_tag, "status": device.status},
                    )

                out: DeviceAdminOut | list[DeviceAdminOut]
                if data.quantity == 1:
                    out = DeviceAdminOut.model_validate(created_devices[0])
                    serialized = out.model_dump(mode="json")
                else:
                    out = [DeviceAdminOut.model_validate(d) for d in created_devices]
                    serialized = [item.model_dump(mode="json") for item in out]

                save_idempotent_response(
                    session,
                    admin.id,
                    "POST",
                    "/api/v1/devices",
                    idempotency_key,
                    req_hash,
                    201,
                    {"success": True, "data": serialized},
                )
                return out

        return run_with_sqlite_retry(_tx)

    def update_device(
        self, session: Session, admin: User, device_id: str, data: DeviceUpdate
    ) -> DeviceAdminOut:
        def _tx() -> DeviceAdminOut:
            with begin_immediate(session):
                device = self.repo.get_device_by_id(session, device_id)
                if device is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Device not found")

                before = {
                    "name": device.name,
                    "location": device.location,
                    "warranty_expire_at": device.warranty_expire_at,
                    "purchase_price": float(device.purchase_price) if device.purchase_price is not None else None,
                    "supplier": device.supplier,
                }
                updates: dict[str, Any] = {}
                if data.name is not None:
                    updates["name"] = data.name
                if data.location is not None:
                    updates["location"] = data.location
                if data.warranty_expire_at is not None:
                    updates["warranty_expire_at"] = data.warranty_expire_at
                if data.purchase_price is not None:
                    updates["purchase_price"] = data.purchase_price
                if data.supplier is not None:
                    updates["supplier"] = data.supplier

                if updates:
                    updated = self.repo.update_device_with_version(
                        session, device_id, data.version, updates
                    )
                    if updated == 0:
                        raise AppException(
                            409,
                            ErrorCode.OPTIMISTIC_LOCK_CONFLICT,
                            "Device was modified by another request",
                        )
                session.expire(device)
                refreshed = self.repo.get_device_by_id(session, device_id)
                assert refreshed is not None
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="DEVICE_UPDATED",
                    entity_type="device",
                    entity_id=device_id,
                    before=before,
                    after={"name": refreshed.name, "supplier": refreshed.supplier},
                )
                return DeviceAdminOut.model_validate(refreshed)

        return run_with_sqlite_retry(_tx)

    def change_device_status(
        self, session: Session, admin: User, device_id: str, data: DeviceStatusUpdate
    ) -> DeviceAdminOut:
        def _tx() -> DeviceAdminOut:
            with begin_immediate(session):
                device = self.repo.get_device_by_id(session, device_id)
                if device is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Device not found")

                allowed = ALLOWED_DEVICE_TRANSITIONS.get(device.status, set())
                if data.status not in allowed:
                    raise AppException(
                        409,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        f"Cannot transition device from {device.status} to {data.status}",
                    )
                if data.status == "ASSIGNED":
                    raise AppException(
                        400,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        "Use assignments API to assign a device to a user",
                    )

                old_status = device.status
                updated = self.repo.update_device_with_version(
                    session, device_id, data.version, {"status": data.status}
                )
                if updated == 0:
                    raise AppException(
                        409,
                        ErrorCode.OPTIMISTIC_LOCK_CONFLICT,
                        "Device was modified concurrently",
                    )

                if old_status == "ASSIGNED":
                    from app.modules.assignments.service import close_active_assignment

                    close_active_assignment(
                        session,
                        device_id,
                        actor=admin,
                        reason=f"Admin chuyển trạng thái thiết bị từ {old_status} sang {data.status}",
                        target_device_status=None,
                        logs=self.logs,
                    )

                session.expire(device)
                refreshed = self.repo.get_device_by_id(session, device_id)
                assert refreshed is not None
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="DEVICE_STATUS_CHANGED",
                    entity_type="device",
                    entity_id=device_id,
                    before={"status": old_status},
                    after={"status": data.status},
                )
                return DeviceAdminOut.model_validate(refreshed)

        return run_with_sqlite_retry(_tx)

    def delete_device(self, session: Session, admin: User, device_id: str) -> None:
        def _tx() -> None:
            with begin_immediate(session):
                device = self.repo.get_device_by_id(session, device_id)
                if device is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Device not found")
                if device.status == "ASSIGNED":
                    raise AppException(
                        409,
                        ErrorCode.CONFLICT,
                        "Cannot delete a device that is currently ASSIGNED",
                    )
                device.deleted_at = utc_now()
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="DEVICE_DELETED",
                    entity_type="device",
                    entity_id=device.id,
                    before={"status": device.status},
                    after={"deleted_at": device.deleted_at},
                )

        run_with_sqlite_retry(_tx)
