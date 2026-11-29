from __future__ import annotations

from sqlalchemy import select, update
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
from app.modules.logs.service import LogsService
from app.modules.notifications.service import NotificationsService
from app.modules.requests.models import Request, RequestItem
from app.modules.requests.repository import RequestsRepository
from app.modules.requests.schemas import (
    BacklogItemOut,
    RequestCreate,
    RequestFulfill,
    RequestItemOut,
    RequestOut,
    RequestReject,
)
from app.modules.requests.state_machine import derive_request_status
from app.modules.users.models import User


class RequestsService:
    def __init__(
        self,
        repo: RequestsRepository | None = None,
        logs: LogsService | None = None,
        notifications: NotificationsService | None = None,
    ) -> None:
        self.repo = repo or RequestsRepository()
        self.logs = logs or LogsService()
        self.notifications = notifications or NotificationsService()

    def _to_out(self, session: Session, req: Request) -> RequestOut:
        dto = RequestOut.model_validate(req)
        dto.items = [RequestItemOut.model_validate(i) for i in self.repo.get_items(session, req.id)]
        return dto

    def list_requests(
        self,
        session: Session,
        current_user: User,
        params: PaginationParams,
        status: str | None = None,
    ) -> tuple[list[RequestOut], PaginationMeta]:
        items, total = self.repo.list_requests(
            session,
            params,
            is_admin=current_user.role == "ADMIN",
            current_user_id=current_user.id,
            status=status,
        )
        return (
            [self._to_out(session, r) for r in items],
            build_pagination_meta(params.page, params.page_size, total),
        )

    def get_request(self, session: Session, current_user: User, request_id: str) -> RequestOut:
        req = self.repo.get_by_id(session, request_id)
        if req is None:
            raise AppException(404, ErrorCode.NOT_FOUND, "Request not found")
        if current_user.role != "ADMIN" and req.requester_id != current_user.id:
            raise AppException(404, ErrorCode.NOT_FOUND, "Request not found")
        return self._to_out(session, req)

    def create_request(
        self,
        session: Session,
        user: User,
        data: RequestCreate,
        idempotency_key: str | None = None,
    ) -> RequestOut:
        req_hash = compute_request_hash(data.model_dump())

        def _tx() -> RequestOut:
            with begin_immediate(session):
                cached = get_idempotent_response(
                    session, user.id, "POST", "/api/v1/requests", idempotency_key, req_hash
                )
                if cached is not None:
                    return RequestOut.model_validate(cached[1]["data"])

                req = Request(requester_id=user.id, status="PENDING", reason=data.reason)
                session.add(req)
                session.flush()

                for item in data.items:
                    model = session.scalar(
                        select(DeviceModel).where(
                            DeviceModel.id == item.model_id,
                            DeviceModel.deleted_at.is_(None),
                        )
                    )
                    if model is None:
                        raise AppException(
                            404, ErrorCode.NOT_FOUND, f"Device model {item.model_id} not found"
                        )
                    session.add(
                        RequestItem(
                            request_id=req.id,
                            model_id=item.model_id,
                            quantity_requested=item.quantity_requested,
                        )
                    )
                session.flush()

                self.logs.record_audit(
                    session,
                    actor_id=user.id,
                    action="REQUEST_CREATED",
                    entity_type="request",
                    entity_id=req.id,
                    after={"status": "PENDING", "items_count": len(data.items)},
                )
                self.notifications.notify_admins_in_tx(
                    session,
                    notif_type="REQUEST_NEW",
                    title="New IT equipment request",
                    message=f"{user.username} submitted a new equipment request.",
                    entity_type="request",
                    entity_id=req.id,
                )

                out = self._to_out(session, req)
                save_idempotent_response(
                    session,
                    user.id,
                    "POST",
                    "/api/v1/requests",
                    idempotency_key,
                    req_hash,
                    201,
                    {"success": True, "data": out.model_dump(mode="json")},
                )
                return out

        return run_with_sqlite_retry(_tx)

    def cancel_request(self, session: Session, user: User, request_id: str) -> RequestOut:
        def _tx() -> RequestOut:
            with begin_immediate(session):
                now = utc_now()
                res = session.execute(
                    update(Request)
                    .where(
                        Request.id == request_id,
                        Request.requester_id == user.id,
                        Request.status == "PENDING",
                        Request.deleted_at.is_(None),
                    )
                    .values(status="CANCELLED", version=Request.version + 1, updated_at=now)
                )
                if (res.rowcount or 0) == 0:
                    existing = self.repo.get_by_id(session, request_id)
                    if existing is None or existing.requester_id != user.id:
                        raise AppException(404, ErrorCode.NOT_FOUND, "Request not found")
                    raise AppException(
                        409,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        f"Cannot cancel request in status {existing.status}",
                    )
                req = self.repo.get_by_id(session, request_id)
                assert req is not None
                self.logs.record_audit(
                    session,
                    actor_id=user.id,
                    action="REQUEST_CANCELLED",
                    entity_type="request",
                    entity_id=req.id,
                    before={"status": "PENDING"},
                    after={"status": "CANCELLED"},
                )
                return self._to_out(session, req)

        return run_with_sqlite_retry(_tx)

    def close_partial_request(
        self, session: Session, admin: User, request_id: str, note: str | None = None
    ) -> RequestOut:
        """Closes remaining unfulfilled items of an APPROVED or PARTIALLY_FULFILLED request (status -> CLOSED).
        Already-fulfilled items and stock movements are preserved.
        """
        def _tx() -> RequestOut:
            with begin_immediate(session):
                existing = self.repo.get_by_id(session, request_id)
                if existing is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Request not found")
                if existing.status not in ("APPROVED", "PARTIALLY_FULFILLED"):
                    raise AppException(
                        409,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        f"Only APPROVED or PARTIALLY_FULFILLED requests can be closed (current: {existing.status})",
                    )

                old_status = existing.status
                now = utc_now()
                res = session.execute(
                    update(Request)
                    .where(
                        Request.id == request_id,
                        Request.status.in_(("APPROVED", "PARTIALLY_FULFILLED")),
                        Request.deleted_at.is_(None),
                    )
                    .values(status="CLOSED", version=Request.version + 1, updated_at=now)
                )
                if (res.rowcount or 0) == 0:
                    raise AppException(
                        409,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        "Request status changed concurrently",
                    )
                req = self.repo.get_by_id(session, request_id)
                assert req is not None
                items = self.repo.get_items(session, req.id)
                total_req = sum(i.quantity_requested for i in items)
                total_ful = sum(i.quantity_fulfilled for i in items)

                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="REQUEST_CLOSED",
                    entity_type="request",
                    entity_id=req.id,
                    before={"status": old_status},
                    after={"status": "CLOSED", "progress": f"{total_ful}/{total_req}", "note": note},
                )
                self.notifications.create_in_tx(
                    session,
                    recipient_id=req.requester_id,
                    notif_type="REQUEST_STATUS",
                    title="Partial request closed",
                    message=f"Admin đã đóng phần còn lại của yêu cầu ({total_ful}/{total_req} đã cấp được giữ nguyên).",
                    entity_type="request",
                    entity_id=req.id,
                )
                return self._to_out(session, req)

        return run_with_sqlite_retry(_tx)

    def approve_request(self, session: Session, admin: User, request_id: str) -> RequestOut:
        def _tx() -> RequestOut:
            with begin_immediate(session):
                now = utc_now()
                # Atomic conditional UPDATE prevents two admins from racing approve/reject
                res = session.execute(
                    update(Request)
                    .where(
                        Request.id == request_id,
                        Request.status == "PENDING",
                        Request.deleted_at.is_(None),
                    )
                    .values(
                        status="APPROVED",
                        reviewed_by_id=admin.id,
                        reviewed_at=now,
                        version=Request.version + 1,
                        updated_at=now,
                    )
                )
                if (res.rowcount or 0) == 0:
                    existing = self.repo.get_by_id(session, request_id)
                    if existing is None:
                        raise AppException(404, ErrorCode.NOT_FOUND, "Request not found")
                    raise AppException(
                        409,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        f"Request is already {existing.status}",
                    )
                req = self.repo.get_by_id(session, request_id)
                assert req is not None
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="REQUEST_APPROVED",
                    entity_type="request",
                    entity_id=req.id,
                    before={"status": "PENDING"},
                    after={"status": "APPROVED"},
                )
                self.notifications.create_in_tx(
                    session,
                    recipient_id=req.requester_id,
                    notif_type="REQUEST_STATUS",
                    title="Request approved",
                    message=f"Your equipment request was approved by {admin.username}.",
                    entity_type="request",
                    entity_id=req.id,
                )
                return self._to_out(session, req)

        return run_with_sqlite_retry(_tx)

    def reject_request(
        self, session: Session, admin: User, request_id: str, data: RequestReject
    ) -> RequestOut:
        def _tx() -> RequestOut:
            with begin_immediate(session):
                now = utc_now()
                res = session.execute(
                    update(Request)
                    .where(
                        Request.id == request_id,
                        Request.status == "PENDING",
                        Request.deleted_at.is_(None),
                    )
                    .values(
                        status="REJECTED",
                        reviewed_by_id=admin.id,
                        reviewed_at=now,
                        reject_reason=data.reject_reason,
                        version=Request.version + 1,
                        updated_at=now,
                    )
                )
                if (res.rowcount or 0) == 0:
                    existing = self.repo.get_by_id(session, request_id)
                    if existing is None:
                        raise AppException(404, ErrorCode.NOT_FOUND, "Request not found")
                    raise AppException(
                        409,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        f"Request is already {existing.status}",
                    )
                req = self.repo.get_by_id(session, request_id)
                assert req is not None
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="REQUEST_REJECTED",
                    entity_type="request",
                    entity_id=req.id,
                    before={"status": "PENDING"},
                    after={"status": "REJECTED", "reject_reason": data.reject_reason},
                )
                self.notifications.create_in_tx(
                    session,
                    recipient_id=req.requester_id,
                    notif_type="REQUEST_STATUS",
                    title="Request rejected",
                    message=f"Your equipment request was rejected: {data.reject_reason}",
                    entity_type="request",
                    entity_id=req.id,
                )
                return self._to_out(session, req)

        return run_with_sqlite_retry(_tx)

    def fulfill_request(
        self,
        session: Session,
        admin: User,
        request_id: str,
        data: RequestFulfill,
        idempotency_key: str | None = None,
    ) -> RequestOut:
        path = f"/api/v1/requests/{request_id}/fulfill"
        req_hash = compute_request_hash(data.model_dump())

        def _tx() -> RequestOut:
            # BEGIN IMMEDIATE ensures atomic stock decrement / asset selection without lost updates
            with begin_immediate(session):
                cached = get_idempotent_response(
                    session, admin.id, "POST", path, idempotency_key, req_hash
                )
                if cached is not None:
                    return RequestOut.model_validate(cached[1]["data"])

                req = self.repo.get_by_id(session, request_id)
                if req is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "Request not found")
                if req.status not in ("APPROVED", "PARTIALLY_FULFILLED"):
                    raise AppException(
                        409,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        f"Request must be APPROVED or PARTIALLY_FULFILLED before fulfillment (current: {req.status})",
                    )

                old_status = req.status
                now = utc_now()
                items = self.repo.get_items(session, req.id)
                fulfilled_in_call = 0

                for item in items:
                    remaining = item.quantity_requested - item.quantity_fulfilled
                    if remaining <= 0:
                        continue

                    model = session.get(DeviceModel, item.model_id)
                    if model is None:
                        raise AppException(404, ErrorCode.NOT_FOUND, "Device model not found")
                    cat = session.get(Category, model.category_id)
                    assert cat is not None

                    if cat.kind == "CONSUMABLE":
                        stock = session.scalar(
                            select(StockItem).where(StockItem.model_id == model.id)
                        )
                        available = stock.quantity if stock else 0
                        take = min(remaining, available)
                        if take <= 0:
                            continue

                        # Atomic conditional decrement + DB CHECK(quantity >= 0) guarantees stock never goes negative
                        res = session.execute(
                            update(StockItem)
                            .where(
                                StockItem.model_id == model.id,
                                StockItem.quantity >= take,
                            )
                            .values(
                                quantity=StockItem.quantity - take,
                                version=StockItem.version + 1,
                                updated_at=now,
                            )
                        )
                        if (res.rowcount or 0) == 0:
                            continue

                        updated_stock = session.scalar(
                            select(StockItem).where(StockItem.model_id == model.id)
                        )
                        assert updated_stock is not None
                        session.add(
                            StockMovement(
                                model_id=model.id,
                                movement_type="FULFILL",
                                quantity_delta=-take,
                                quantity_after=updated_stock.quantity,
                                actor_id=admin.id,
                                reference_type="request",
                                reference_id=req.id,
                                note=data.note or f"Fulfilled request {req.id}",
                            )
                        )
                        session.add(
                            Assignment(
                                device_id=None,
                                model_id=model.id,
                                quantity=take,
                                assigned_to_user_id=req.requester_id,
                                assigned_by_user_id=admin.id,
                                request_id=req.id,
                                assigned_at=now,
                                note=data.note,
                            )
                        )
                        item.quantity_fulfilled += take
                        fulfilled_in_call += take
                    else:
                        preferred_ids = (data.device_ids or {}).get(model.id, [])
                        for idx in range(remaining):
                            assigned_device_id: str | None = None
                            if idx < len(preferred_ids):
                                candidate_id = preferred_ids[idx]
                                res = session.execute(
                                    update(Device)
                                    .where(
                                        Device.id == candidate_id,
                                        Device.model_id == model.id,
                                        Device.status == "IN_STOCK",
                                        Device.deleted_at.is_(None),
                                    )
                                    .values(
                                        status="ASSIGNED",
                                        version=Device.version + 1,
                                        updated_at=now,
                                    )
                                )
                                if (res.rowcount or 0) == 1:
                                    assigned_device_id = candidate_id
                            else:
                                # Pick any IN_STOCK device for this model; conditional UPDATE acts as SQLite substitute for SKIP LOCKED
                                candidates = list(
                                    session.scalars(
                                        select(Device.id).where(
                                            Device.model_id == model.id,
                                            Device.status == "IN_STOCK",
                                            Device.deleted_at.is_(None),
                                        )
                                    ).all()
                                )
                                for cid in candidates:
                                    res = session.execute(
                                        update(Device)
                                        .where(
                                            Device.id == cid,
                                            Device.status == "IN_STOCK",
                                            Device.deleted_at.is_(None),
                                        )
                                        .values(
                                            status="ASSIGNED",
                                            version=Device.version + 1,
                                            updated_at=now,
                                        )
                                    )
                                    if (res.rowcount or 0) == 1:
                                        assigned_device_id = cid
                                        break

                            if assigned_device_id is None:
                                break

                            session.add(
                                Assignment(
                                    device_id=assigned_device_id,
                                    model_id=model.id,
                                    quantity=1,
                                    assigned_to_user_id=req.requester_id,
                                    assigned_by_user_id=admin.id,
                                    request_id=req.id,
                                    assigned_at=now,
                                    note=data.note,
                                )
                            )
                            item.quantity_fulfilled += 1
                            fulfilled_in_call += 1

                if fulfilled_in_call == 0:
                    raise AppException(
                        409,
                        ErrorCode.OUT_OF_STOCK,
                        "Insufficient stock to fulfill any remaining items",
                    )

                new_status = derive_request_status(items)
                all_done = new_status == "FULFILLED"
                total_req = sum(i.quantity_requested for i in items)
                total_ful = sum(i.quantity_fulfilled for i in items)

                req_res = session.execute(
                    update(Request)
                    .where(
                        Request.id == req.id,
                        Request.status.in_(("APPROVED", "PARTIALLY_FULFILLED")),
                        Request.status == old_status,
                    )
                    .values(status=new_status, version=Request.version + 1, updated_at=now)
                )
                if (req_res.rowcount or 0) == 0:
                    raise AppException(
                        409,
                        ErrorCode.INVALID_STATE_TRANSITION,
                        "Request status changed concurrently",
                    )

                session.expire(req)
                refreshed = self.repo.get_by_id(session, req.id)
                assert refreshed is not None
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="REQUEST_FULFILLED" if all_done else "REQUEST_PARTIALLY_FULFILLED",
                    entity_type="request",
                    entity_id=refreshed.id,
                    before={"status": old_status},
                    after={
                        "status": new_status,
                        "fulfilled_units": fulfilled_in_call,
                        "progress": f"{total_ful}/{total_req}",
                    },
                )
                self.notifications.create_in_tx(
                    session,
                    recipient_id=refreshed.requester_id,
                    notif_type="REQUEST_STATUS",
                    title="Request fulfilled" if all_done else "Request partially fulfilled",
                    message=(
                        f"Your IT equipment request has been fulfilled ({total_ful}/{total_req})."
                        if all_done
                        else f"Đã cấp {total_ful}/{total_req} thiết bị/vật tư; phần còn lại đang chờ hàng."
                    ),
                    entity_type="request",
                    entity_id=refreshed.id,
                )

                out = self._to_out(session, refreshed)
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

    def list_backlog(self, session: Session, limit: int = 100) -> list[BacklogItemOut]:
        rows = session.execute(
            select(Request, RequestItem, DeviceModel.name)
            .join(RequestItem, RequestItem.request_id == Request.id)
            .join(DeviceModel, DeviceModel.id == RequestItem.model_id)
            .where(
                Request.deleted_at.is_(None),
                Request.status.in_(("APPROVED", "PARTIALLY_FULFILLED")),
                RequestItem.quantity_fulfilled < RequestItem.quantity_requested,
            )
            .order_by(Request.created_at.asc())
            .limit(limit)
        ).all()
        return [
            BacklogItemOut(
                request_id=req.id,
                requester_id=req.requester_id,
                request_status=req.status,
                request_created_at=req.created_at,
                item_id=item.id,
                model_id=item.model_id,
                model_name=model_name,
                quantity_requested=item.quantity_requested,
                quantity_fulfilled=item.quantity_fulfilled,
                quantity_remaining=item.quantity_requested - item.quantity_fulfilled,
            )
            for req, item, model_name in rows
        ]
