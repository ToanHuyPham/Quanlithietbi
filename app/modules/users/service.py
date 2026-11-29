from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import begin_immediate, run_with_sqlite_retry, utc_now
from app.core.exceptions import AppException, ErrorCode
from app.core.idempotency import (
    compute_request_hash,
    get_idempotent_response,
    save_idempotent_response,
)
from app.core.pagination import PaginationParams, build_pagination_meta
from app.core.responses import PaginationMeta
from app.core.security import generate_temp_password, hash_password
from app.modules.auth.repository import AuthRepository
from app.modules.logs.service import LogsService
from app.modules.users.models import User
from app.modules.users.repository import UsersRepository
from app.modules.users.schemas import (
    ResetPasswordOut,
    UserAssignedDeviceOut,
    UserCreate,
    UserCreatedOut,
    UserOut,
    UserSelfUpdate,
    UserUpdate,
)


class UsersService:
    def __init__(
        self,
        repo: UsersRepository | None = None,
        auth_repo: AuthRepository | None = None,
        logs: LogsService | None = None,
    ) -> None:
        self.repo = repo or UsersRepository()
        self.auth_repo = auth_repo or AuthRepository()
        self.logs = logs or LogsService()

    def _to_out(self, session: Session, user: User) -> UserOut:
        out = UserOut.model_validate(user)
        devices_map = self.repo.get_assigned_devices_by_users(session, [user.id])
        assigned = [UserAssignedDeviceOut(**d) for d in devices_map.get(user.id, [])]
        out.assigned_devices = assigned
        out.assigned_devices_count = len(assigned)
        return out

    def list_users(
        self,
        session: Session,
        params: PaginationParams,
        role: str | None = None,
        is_active: bool | None = None,
        search: str | None = None,
    ) -> tuple[list[UserOut], PaginationMeta]:
        items, total = self.repo.list_users(session, params, role, is_active, search)
        devices_map = self.repo.get_assigned_devices_by_users(session, [u.id for u in items])
        result: list[UserOut] = []
        for u in items:
            dto = UserOut.model_validate(u)
            assigned = [UserAssignedDeviceOut(**d) for d in devices_map.get(u.id, [])]
            dto.assigned_devices = assigned
            dto.assigned_devices_count = len(assigned)
            result.append(dto)
        return result, build_pagination_meta(params.page, params.page_size, total)

    def get_user(self, session: Session, user_id: str) -> UserOut:
        user = self.repo.get_by_id(session, user_id)
        if user is None:
            raise AppException(404, ErrorCode.NOT_FOUND, "User not found")
        return self._to_out(session, user)

    def create_user(
        self,
        session: Session,
        admin: User,
        data: UserCreate,
        idempotency_key: str | None = None,
    ) -> UserCreatedOut:
        req_hash = compute_request_hash(data.model_dump(exclude={"temp_password"}))
        temp_pw = data.temp_password or get_settings().DEFAULT_USER_PASSWORD
        pw_hash = hash_password(temp_pw)

        def _tx() -> UserCreatedOut:
            with begin_immediate(session):
                cached = get_idempotent_response(
                    session, admin.id, "POST", "/api/v1/users", idempotency_key, req_hash
                )
                if cached is not None:
                    return UserCreatedOut.model_validate(cached[1]["data"])

                if self.repo.get_by_username_or_email(session, data.username, data.email):
                    raise AppException(409, ErrorCode.CONFLICT, "Username or email already exists")

                user = User(
                    username=data.username,
                    email=str(data.email),
                    full_name=data.full_name,
                    date_of_birth=data.date_of_birth,
                    joined_at=data.joined_at,
                    phone=data.phone,
                    department=data.department,
                    password_hash=pw_hash,
                    role=data.role,
                    is_active=True,
                    must_change_password=True,
                )
                session.add(user)
                session.flush()

                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="USER_CREATED",
                    entity_type="user",
                    entity_id=user.id,
                    after={"username": user.username, "role": user.role, "email": user.email},
                )
                out = UserCreatedOut(user=UserOut.model_validate(user), temp_password=temp_pw)
                save_idempotent_response(
                    session,
                    admin.id,
                    "POST",
                    "/api/v1/users",
                    idempotency_key,
                    req_hash,
                    201,
                    {"success": True, "data": out.model_dump(mode="json")},
                )
                return out

        return run_with_sqlite_retry(_tx)

    def update_user(
        self, session: Session, admin: User, user_id: str, data: UserUpdate
    ) -> UserOut:
        def _tx() -> UserOut:
            with begin_immediate(session):
                target = self.repo.get_by_id(session, user_id)
                if target is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "User not found")

                if target.id == admin.id and data.role is not None and data.role != "ADMIN":
                    raise AppException(400, ErrorCode.FORBIDDEN, "Cannot demote your own account")

                if (
                    target.role == "ADMIN"
                    and target.is_active
                    and data.role == "USER"
                    and self.repo.count_active_admins(session) <= 1
                ):
                    raise AppException(
                        409, ErrorCode.CONFLICT, "System must have at least one active ADMIN"
                    )

                before = {
                    "email": target.email,
                    "full_name": target.full_name,
                    "role": target.role,
                }
                updates: dict[str, Any] = {}
                if data.email is not None:
                    updates["email"] = str(data.email)
                if data.full_name is not None:
                    updates["full_name"] = data.full_name
                if data.date_of_birth is not None:
                    updates["date_of_birth"] = data.date_of_birth
                if data.joined_at is not None:
                    updates["joined_at"] = data.joined_at
                if data.phone is not None:
                    updates["phone"] = data.phone
                if data.department is not None:
                    updates["department"] = data.department
                if data.role is not None:
                    updates["role"] = data.role

                if updates:
                    updated = self.repo.update_with_version(session, user_id, data.version, updates)
                    if updated == 0:
                        raise AppException(
                            409,
                            ErrorCode.OPTIMISTIC_LOCK_CONFLICT,
                            "User was modified by another request",
                        )

                session.expire(target)
                refreshed = self.repo.get_by_id(session, user_id)
                assert refreshed is not None
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="USER_UPDATED",
                    entity_type="user",
                    entity_id=user_id,
                    before=before,
                    after={
                        "email": refreshed.email,
                        "full_name": refreshed.full_name,
                        "role": refreshed.role,
                    },
                )
                return self._to_out(session, refreshed)

        return run_with_sqlite_retry(_tx)

    def update_my_profile(
        self, session: Session, current_user: User, data: UserSelfUpdate
    ) -> UserOut:
        def _tx() -> UserOut:
            with begin_immediate(session):
                target = self.repo.get_by_id(session, current_user.id)
                if target is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "User not found")

                before = {
                    "email": target.email,
                    "full_name": target.full_name,
                    "date_of_birth": target.date_of_birth,
                    "phone": target.phone,
                    "department": target.department,
                }
                updates: dict[str, Any] = {}
                if data.email is not None:
                    updates["email"] = str(data.email)
                if data.full_name is not None:
                    updates["full_name"] = data.full_name
                if data.date_of_birth is not None:
                    updates["date_of_birth"] = data.date_of_birth
                if data.phone is not None:
                    updates["phone"] = data.phone
                if data.department is not None:
                    updates["department"] = data.department

                if updates:
                    try:
                        updated = self.repo.update_with_version(
                            session, current_user.id, data.version, updates
                        )
                    except IntegrityError as exc:
                        raise AppException(409, ErrorCode.CONFLICT, "Email already exists") from exc
                    if updated == 0:
                        raise AppException(
                            409,
                            ErrorCode.OPTIMISTIC_LOCK_CONFLICT,
                            "User was modified by another request",
                        )

                session.expire(target)
                refreshed = self.repo.get_by_id(session, current_user.id)
                assert refreshed is not None
                self.logs.record_audit(
                    session,
                    actor_id=current_user.id,
                    action="USER_SELF_UPDATED",
                    entity_type="user",
                    entity_id=current_user.id,
                    before=before,
                    after={
                        "email": refreshed.email,
                        "full_name": refreshed.full_name,
                        "date_of_birth": refreshed.date_of_birth,
                        "phone": refreshed.phone,
                        "department": refreshed.department,
                    },
                )
                return self._to_out(session, refreshed)

        return run_with_sqlite_retry(_tx)

    def _reclaim_user_devices(
        self, session: Session, admin: User, target: User, reason: str
    ) -> None:
        from app.modules.assignments.models import Assignment
        from app.modules.assignments.service import close_active_assignment, return_consumable

        active_rows = list(
            session.scalars(
                select(Assignment).where(
                    Assignment.assigned_to_user_id == target.id,
                    Assignment.returned_at.is_(None),
                )
            )
        )
        now = utc_now()
        for asn in active_rows:
            if asn.device_id is not None:
                close_active_assignment(
                    session,
                    asn.device_id,
                    actor=admin,
                    reason=reason,
                    target_device_status="IN_STOCK",
                    logs=self.logs,
                )
            else:
                return_consumable(
                    session,
                    asn,
                    actor=admin,
                    at=now,
                    reason=reason,
                    logs=self.logs,
                )

    def delete_user(self, session: Session, admin: User, user_id: str) -> None:
        if user_id == admin.id:
            raise AppException(400, ErrorCode.FORBIDDEN, "Cannot delete your own account")

        def _tx() -> None:
            with begin_immediate(session):
                target = self.repo.get_by_id(session, user_id)
                if target is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "User not found")
                if (
                    target.role == "ADMIN"
                    and target.is_active
                    and self.repo.count_active_admins(session) <= 1
                ):
                    raise AppException(
                        409, ErrorCode.CONFLICT, "System must have at least one active ADMIN"
                    )

                target.deleted_at = utc_now()
                target.is_active = False
                target.token_version += 1
                self.auth_repo.revoke_all_user_tokens(session, target.id)
                self._reclaim_user_devices(
                    session, admin, target, f"Tài khoản {target.username} bị khóa"
                )
                self._reclaim_user_devices(
                    session, admin, target, f"Tài khoản {target.username} bị xóa"
                )
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="USER_DELETED",
                    entity_type="user",
                    entity_id=target.id,
                    before={"is_active": True},
                    after={"deleted_at": target.deleted_at},
                )

        run_with_sqlite_retry(_tx)

    def lock_user(self, session: Session, admin: User, user_id: str) -> UserOut:
        if user_id == admin.id:
            raise AppException(400, ErrorCode.FORBIDDEN, "Cannot lock your own account")

        def _tx() -> UserOut:
            with begin_immediate(session):
                target = self.repo.get_by_id(session, user_id)
                if target is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "User not found")
                if (
                    target.role == "ADMIN"
                    and target.is_active
                    and self.repo.count_active_admins(session) <= 1
                ):
                    raise AppException(
                        409, ErrorCode.CONFLICT, "System must have at least one active ADMIN"
                    )

                target.is_active = False
                target.token_version += 1
                self.auth_repo.revoke_all_user_tokens(session, target.id)
                self._reclaim_user_devices(
                    session, admin, target, f"Tài khoản {target.username} bị khóa"
                )
                self.logs.record_auth(
                    session,
                    user_id=target.id,
                    username=target.username,
                    event_type="ACCOUNT_LOCKED",
                    reason=f"Locked by admin {admin.username}",
                )
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="USER_LOCKED",
                    entity_type="user",
                    entity_id=target.id,
                    before={"is_active": True},
                    after={"is_active": False},
                )
                return UserOut.model_validate(target)

        return run_with_sqlite_retry(_tx)

    def unlock_user(self, session: Session, admin: User, user_id: str) -> UserOut:
        def _tx() -> UserOut:
            with begin_immediate(session):
                target = self.repo.get_by_id(session, user_id)
                if target is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "User not found")
                target.is_active = True
                target.locked_until = None
                self.logs.record_auth(
                    session,
                    user_id=target.id,
                    username=target.username,
                    event_type="ACCOUNT_UNLOCKED",
                    reason=f"Unlocked by admin {admin.username}",
                )
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="USER_UNLOCKED",
                    entity_type="user",
                    entity_id=target.id,
                    before={"is_active": False},
                    after={"is_active": True},
                )
                return UserOut.model_validate(target)

        return run_with_sqlite_retry(_tx)

    def reset_password(self, session: Session, admin: User, user_id: str) -> ResetPasswordOut:
        temp_pw = generate_temp_password()
        pw_hash = hash_password(temp_pw)

        def _tx() -> ResetPasswordOut:
            with begin_immediate(session):
                target = self.repo.get_by_id(session, user_id)
                if target is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "User not found")
                target.password_hash = pw_hash
                target.must_change_password = True
                target.token_version += 1
                self.auth_repo.revoke_all_user_tokens(session, target.id)
                self.logs.record_auth(
                    session,
                    user_id=target.id,
                    username=target.username,
                    event_type="PASSWORD_RESET",
                    reason=f"Reset by admin {admin.username}",
                )
                self.logs.record_audit(
                    session,
                    actor_id=admin.id,
                    action="USER_PASSWORD_RESET",
                    entity_type="user",
                    entity_id=target.id,
                )
                return ResetPasswordOut(user_id=target.id, temp_password=temp_pw)

        return run_with_sqlite_retry(_tx)
