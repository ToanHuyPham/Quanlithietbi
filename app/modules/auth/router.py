from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_db
from app.core.responses import ApiResponse, ok
from app.modules.auth.schemas import (
    AuthMeOut,
    ChangePasswordRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    TokenPairOut,
)
from app.modules.auth.service import AuthService
from app.modules.users.models import User
from app.modules.users.repository import UsersRepository

router = APIRouter(prefix="/auth", tags=["Auth"])
_service = AuthService()
_users_repo = UsersRepository()


@router.post("/login", response_model=ApiResponse[TokenPairOut])
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else None
    ua = request.headers.get("User-Agent")
    result = _service.login(db, payload, ip, ua)
    return ok(result)


@router.post("/refresh", response_model=ApiResponse[TokenPairOut])
def refresh_token(payload: RefreshRequest, db: Session = Depends(get_db)):
    result = _service.refresh(db, payload)
    return ok(result)


@router.post(
    "/logout",
    summary="Logout (revoke current refresh token or all sessions)",
    response_model=ApiResponse[dict],
)
def logout(
    payload: LogoutRequest = Body(default_factory=LogoutRequest),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _service.logout(db, current_user, payload)
    return ok({"logged_out": True})


@router.get("/me", response_model=ApiResponse[AuthMeOut])
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    out = AuthMeOut.model_validate(current_user)
    counts = _users_repo.get_assigned_devices_counts(db, [current_user.id])
    out.assigned_devices_count = counts.get(current_user.id, 0)
    return ok(out)


@router.post("/change-password", response_model=ApiResponse[dict])
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = request.client.host if request.client else None
    ua = request.headers.get("User-Agent")
    _service.change_password(db, current_user, payload, ip, ua)
    return ok({"password_changed": True})
