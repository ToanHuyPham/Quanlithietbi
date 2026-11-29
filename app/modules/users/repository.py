from __future__ import annotations

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.core.pagination import PaginationParams
from app.modules.assignments.models import Assignment
from app.modules.devices.models import Device
from app.modules.users.models import User


class UsersRepository:
    def get_by_id(self, session: Session, user_id: str) -> User | None:
        return session.scalar(select(User).where(User.id == user_id, User.deleted_at.is_(None)))

    def get_by_username_or_email(
        self, session: Session, username: str, email: str
    ) -> User | None:
        return session.scalar(
            select(User).where(
                or_(User.username == username, User.email == email),
                User.deleted_at.is_(None),
            )
        )

    def count_active_admins(self, session: Session) -> int:
        return (
            session.scalar(
                select(func.count(User.id)).where(
                    User.role == "ADMIN",
                    User.is_active.is_(True),
                    User.deleted_at.is_(None),
                )
            )
            or 0
        )

    def list_users(
        self,
        session: Session,
        params: PaginationParams,
        role: str | None = None,
        is_active: bool | None = None,
        search: str | None = None,
    ) -> tuple[list[User], int]:
        stmt = select(User).where(User.deleted_at.is_(None))
        count_stmt = select(func.count(User.id)).where(User.deleted_at.is_(None))

        if role:
            stmt = stmt.where(User.role == role)
            count_stmt = count_stmt.where(User.role == role)
        if is_active is not None:
            stmt = stmt.where(User.is_active.is_(is_active))
            count_stmt = count_stmt.where(User.is_active.is_(is_active))
        if search:
            like = f"%{search}%"
            cond = or_(
                User.username.ilike(like),
                User.full_name.ilike(like),
                User.email.ilike(like),
            )
            stmt = stmt.where(cond)
            count_stmt = count_stmt.where(cond)

        sort_col = getattr(User, params.sort_by, User.created_at)
        stmt = stmt.order_by(sort_col.asc() if params.sort_order == "asc" else sort_col.desc())
        stmt = stmt.offset((params.page - 1) * params.page_size).limit(params.page_size)

        total = session.scalar(count_stmt) or 0
        items = list(session.scalars(stmt).all())
        return items, total

    def list_directory(self, session: Session, search: str | None = None) -> list[User]:
        stmt = select(User).where(User.deleted_at.is_(None), User.is_active.is_(True))
        if search:
            like = f"%{search}%"
            stmt = stmt.where(or_(User.username.ilike(like), User.full_name.ilike(like)))
        return list(session.scalars(stmt.order_by(User.full_name.asc()).limit(100)).all())

    def update_with_version(
        self, session: Session, user_id: str, expected_version: int, values: dict
    ) -> int:
        values["version"] = expected_version + 1
        values["updated_at"] = utc_now()
        res = session.execute(
            update(User)
            .where(User.id == user_id, User.version == expected_version, User.deleted_at.is_(None))
            .values(**values)
        )
        return res.rowcount or 0

    def get_assigned_devices_counts(self, session: Session, user_ids: list[str]) -> dict[str, int]:
        if not user_ids:
            return {}
        rows = session.execute(
            select(Assignment.assigned_to_user_id, func.count(Assignment.id))
            .where(
                Assignment.assigned_to_user_id.in_(user_ids),
                Assignment.device_id.is_not(None),
                Assignment.returned_at.is_(None),
            )
            .group_by(Assignment.assigned_to_user_id)
        ).all()
        return {uid: int(cnt) for uid, cnt in rows}

    def get_assigned_devices_by_users(
        self, session: Session, user_ids: list[str]
    ) -> dict[str, list[dict]]:
        if not user_ids:
            return {}
        rows = session.execute(
            select(
                Assignment.assigned_to_user_id,
                Device.id,
                Device.name,
                Device.asset_tag,
                Device.serial_number,
                Assignment.assigned_at,
            )
            .join(Device, Device.id == Assignment.device_id)
            .where(
                Assignment.assigned_to_user_id.in_(user_ids),
                Assignment.device_id.is_not(None),
                Assignment.returned_at.is_(None),
                Device.deleted_at.is_(None),
            )
            .order_by(Assignment.assigned_at.desc())
        ).all()
        grouped: dict[str, list[dict]] = {}
        for uid, dev_id, name, asset_tag, serial_number, assigned_at in rows:
            grouped.setdefault(uid, []).append(
                {
                    "id": dev_id,
                    "name": name,
                    "asset_tag": asset_tag,
                    "serial_number": serial_number,
                    "assigned_at": assigned_at,
                }
            )
        return grouped
