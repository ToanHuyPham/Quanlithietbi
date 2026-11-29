from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_db, require_admin, require_verified_user
from app.core.pagination import PaginationParams, get_pagination_params
from app.core.responses import ApiResponse, ok
from app.modules.users.models import User
from app.modules.users.schemas import (
    ResetPasswordOut,
    UserCreate,
    UserCreatedOut,
    UserDirectoryOut,
    UserOut,
    UserSelfUpdate,
    UserUpdate,
)
from app.modules.users.service import UsersService

router = APIRouter(prefix="/users", tags=["Users"])
_service = UsersService()


@router.get("", response_model=ApiResponse[list[UserOut]])
def list_users(
    params: PaginationParams = Depends(get_pagination_params),
    role: str | None = Query(None),
    is_active: bool | None = Query(None),
    search: str | None = Query(None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    items, meta = _service.list_users(db, params, role=role, is_active=is_active, search=search)
    return ok(items, meta)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[UserCreatedOut])
def create_user(
    payload: UserCreate,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    result = _service.create_user(db, admin, payload, idempotency_key=idempotency_key)
    return ok(result)


@router.get(
    "/directory",
    summary="List active users for recipient selection (available to all authenticated users)",
    response_model=ApiResponse[list[UserDirectoryOut]],
)
def list_user_directory(
    search: str | None = Query(None),
    _user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    users = _service.repo.list_directory(db, search=search)
    return ok([UserDirectoryOut.model_validate(u) for u in users])


@router.patch(
    "/me",
    summary="Update currently logged-in user's profile (email, full_name)",
    response_model=ApiResponse[UserOut],
)
def update_my_profile(
    payload: UserSelfUpdate,
    current_user: User = Depends(require_verified_user),
    db: Session = Depends(get_db),
):
    return ok(_service.update_my_profile(db, current_user, payload))


@router.get("/{user_id}", response_model=ApiResponse[UserOut])
def get_user(
    user_id: str,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.get_user(db, user_id))


@router.patch("/{user_id}", response_model=ApiResponse[UserOut])
def update_user(
    user_id: str,
    payload: UserUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.update_user(db, admin, user_id, payload))


@router.delete("/{user_id}", response_model=ApiResponse[dict])
def delete_user(
    user_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _service.delete_user(db, admin, user_id)
    return ok({"deleted": True})


@router.post("/{user_id}/lock", response_model=ApiResponse[UserOut])
def lock_user(
    user_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.lock_user(db, admin, user_id))


@router.post("/{user_id}/unlock", response_model=ApiResponse[UserOut])
def unlock_user(
    user_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.unlock_user(db, admin, user_id))


@router.post("/{user_id}/reset-password", response_model=ApiResponse[ResetPasswordOut])
def reset_password(
    user_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return ok(_service.reset_password(db, admin, user_id))
