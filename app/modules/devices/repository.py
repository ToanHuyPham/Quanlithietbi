from __future__ import annotations

from sqlalchemy import Select, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.pagination import PaginationParams
from app.modules.assignments.models import Assignment
from app.modules.devices.models import Category, Device, DeviceModel, StockItem
from app.modules.users.models import User


def _escape_like(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class DevicesRepository:
    def list_categories(self, session: Session, kind: str | None = None) -> list[Category]:
        stmt = select(Category).where(Category.deleted_at.is_(None))
        if kind:
            stmt = stmt.where(Category.kind == kind)
        return list(session.scalars(stmt.order_by(Category.name.asc())).all())

    def get_category_by_id(self, session: Session, category_id: str) -> Category | None:
        return session.scalar(
            select(Category).where(Category.id == category_id, Category.deleted_at.is_(None))
        )

    def get_model_by_id(self, session: Session, model_id: str) -> DeviceModel | None:
        return session.scalar(
            select(DeviceModel).where(DeviceModel.id == model_id, DeviceModel.deleted_at.is_(None))
        )

    def get_stock_by_model(self, session: Session, model_id: str) -> StockItem | None:
        return session.scalar(select(StockItem).where(StockItem.model_id == model_id))

    def get_device_by_id(self, session: Session, device_id: str) -> Device | None:
        return session.scalar(
            select(Device).where(Device.id == device_id, Device.deleted_at.is_(None))
        )

    def get_active_assignment_for_device(
        self, session: Session, device_id: str
    ) -> Assignment | None:
        return session.scalar(
            select(Assignment).where(
                Assignment.device_id == device_id,
                Assignment.returned_at.is_(None),
            )
        )

    def visible_devices_query(self, user: User) -> Select[tuple[Device]]:
        """Single source of truth for device visibility: ADMIN sees all non-deleted; USER sees only currently held."""
        stmt = select(Device).where(Device.deleted_at.is_(None))
        if user.role != "ADMIN":
            stmt = stmt.join(Assignment, Assignment.device_id == Device.id).where(
                Assignment.assigned_to_user_id == user.id,
                Assignment.returned_at.is_(None),
            )
        return stmt

    def get_visible_device_by_id(self, session: Session, user: User, device_id: str) -> Device | None:
        return session.scalar(self.visible_devices_query(user).where(Device.id == device_id))

    def list_devices(
        self,
        session: Session,
        user: User,
        params: PaginationParams,
        status: str | None = None,
        model_id: str | None = None,
        search: str | None = None,
        unassigned_only: bool = False,
    ) -> tuple[list[Device], int]:
        stmt = self.visible_devices_query(user)

        if unassigned_only:
            active_device_ids = select(Assignment.device_id).where(
                Assignment.device_id.is_not(None),
                Assignment.returned_at.is_(None),
            )
            stmt = stmt.where(Device.status == "IN_STOCK", Device.id.notin_(active_device_ids))
        if status:
            stmt = stmt.where(Device.status == status)
        if model_id:
            stmt = stmt.where(Device.model_id == model_id)
        if search:
            like = f"%{_escape_like(search)}%"
            stmt = stmt.where(
                or_(
                    Device.name.ilike(like, escape="\\"),
                    Device.asset_tag.ilike(like, escape="\\"),
                    Device.serial_number.ilike(like, escape="\\"),
                )
            )

        total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        sort_col = getattr(Device, params.sort_by, Device.created_at)
        stmt = stmt.order_by(sort_col.asc() if params.sort_order == "asc" else sort_col.desc())
        stmt = stmt.offset((params.page - 1) * params.page_size).limit(params.page_size)
        items = list(session.scalars(stmt).all())
        return items, total

    def update_device_with_version(
        self, session: Session, device_id: str, expected_version: int, values: dict
    ) -> int:
        values["version"] = expected_version + 1
        values["updated_at"] = utc_now()
        res = session.execute(
            update(Device)
            .where(
                Device.id == device_id,
                Device.version == expected_version,
                Device.deleted_at.is_(None),
            )
            .values(**values)
        )
        return res.rowcount or 0

    def adjust_stock_atomic(
        self, session: Session, model_id: str, delta: int, expected_version: int
    ) -> int:
        now = utc_now()
        stmt = (
            update(StockItem)
            .where(
                StockItem.model_id == model_id,
                StockItem.version == expected_version,
            )
            .values(
                quantity=StockItem.quantity + delta,
                version=expected_version + 1,
                updated_at=now,
            )
        )
        if delta < 0:
            stmt = stmt.where(StockItem.quantity >= -delta)
        res = session.execute(stmt)
        return res.rowcount or 0
