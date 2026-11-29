from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import begin_immediate, run_with_sqlite_retry, utc_now
from app.core.exceptions import AppException, ErrorCode
from app.core.rate_limit import RateLimiterBackend, get_rate_limiter
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.modules.auth.models import RefreshToken
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    TokenPairOut,
)
from app.modules.logs.service import LogsService
from app.modules.users.models import User


class AuthService:
    def __init__(
        self,
        repo: AuthRepository | None = None,
        logs_service: LogsService | None = None,
        rate_limiter: RateLimiterBackend | None = None,
    ) -> None:
        self.repo = repo or AuthRepository()
        self.logs = logs_service or LogsService()
        self.rate_limiter = rate_limiter or get_rate_limiter()

    def login(
        self,
        session: Session,
        data: LoginRequest,
        ip_address: str | None,
        user_agent: str | None,
    ) -> TokenPairOut:
        settings = get_settings()
        keys = [f"user:{data.username.lower()}"]
        if ip_address:
            keys.append(f"ip:{ip_address}")

        self.rate_limiter.check_allowed(session, keys)

        user = self.repo.get_user_by_username(session, data.username)
        pw_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH
        password_ok = verify_password(data.password, pw_hash)

        if user is None or not password_ok:
            locked_until = self.rate_limiter.record_failure(session, keys)

            def _log_fail() -> None:
                with begin_immediate(session):
                    self.logs.record_auth(
                        session,
                        user_id=user.id if user else None,
                        username=data.username,
                        event_type="LOGIN_FAILED",
                        ip_address=ip_address,
                        user_agent=user_agent,
                        reason="Invalid credentials",
                    )
                    if locked_until is not None:
                        self.logs.record_auth(
                            session,
                            user_id=user.id if user else None,
                            username=data.username,
                            event_type="ACCOUNT_LOCKED",
                            ip_address=ip_address,
                            user_agent=user_agent,
                            reason=f"Temporary lockout until {locked_until.isoformat()}",
                        )

            run_with_sqlite_retry(_log_fail)
            raise AppException(401, ErrorCode.INVALID_CREDENTIALS, "Invalid username or password")

        now = utc_now()
        if not user.is_active:
            raise AppException(401, ErrorCode.ACCOUNT_INACTIVE, "Account is deactivated")
        if user.locked_until and user.locked_until > now:
            raise AppException(401, ErrorCode.ACCOUNT_LOCKED, "Account is temporarily locked")

        self.rate_limiter.reset(session, keys)

        raw_refresh = generate_refresh_token()
        refresh_hash = hash_refresh_token(raw_refresh)
        expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

        def _issue() -> TokenPairOut:
            with begin_immediate(session):
                self.repo.create_refresh_token(
                    session,
                    RefreshToken(
                        user_id=user.id,
                        token_hash=refresh_hash,
                        expires_at=expires_at,
                    ),
                )
                self.logs.record_auth(
                    session,
                    user_id=user.id,
                    username=user.username,
                    event_type="LOGIN_SUCCESS",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
            access_token = create_access_token(
                user.id, user.username, user.role, user.token_version
            )
            return TokenPairOut(
                access_token=access_token,
                refresh_token=raw_refresh,
                expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
                must_change_password=user.must_change_password,
            )

        return run_with_sqlite_retry(_issue)

    def refresh(self, session: Session, data: RefreshRequest) -> TokenPairOut:
        settings = get_settings()
        token_hash = hash_refresh_token(data.refresh_token)
        now = utc_now()

        def _tx() -> TokenPairOut:
            with begin_immediate(session):
                existing = self.repo.get_refresh_token_by_hash(session, token_hash)
                if existing is None or existing.revoked_at is not None:
                    raise AppException(401, ErrorCode.TOKEN_REVOKED, "Invalid or revoked refresh token")
                if existing.expires_at <= now:
                    raise AppException(401, ErrorCode.TOKEN_EXPIRED, "Refresh token expired")

                user = self.repo.get_user_by_id(session, existing.user_id)
                if user is None or not user.is_active:
                    raise AppException(401, ErrorCode.ACCOUNT_INACTIVE, "Account is deactivated")
                if user.locked_until and user.locked_until > now:
                    raise AppException(401, ErrorCode.ACCOUNT_LOCKED, "Account is temporarily locked")

                existing.revoked_at = now
                new_raw = generate_refresh_token()
                self.repo.create_refresh_token(
                    session,
                    RefreshToken(
                        user_id=user.id,
                        token_hash=hash_refresh_token(new_raw),
                        expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
                    ),
                )
                access_token = create_access_token(
                    user.id, user.username, user.role, user.token_version
                )
                return TokenPairOut(
                    access_token=access_token,
                    refresh_token=new_raw,
                    expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
                    must_change_password=user.must_change_password,
                )

        return run_with_sqlite_retry(_tx)

    def logout(self, session: Session, user: User, data: LogoutRequest) -> None:
        now = utc_now()

        def _tx() -> None:
            with begin_immediate(session):
                if data.all_sessions:
                    db_user = self.repo.get_user_by_id(session, user.id)
                    if db_user:
                        db_user.token_version += 1
                    self.repo.revoke_all_user_tokens(session, user.id)
                elif data.refresh_token:
                    token = self.repo.get_refresh_token_by_hash(
                        session, hash_refresh_token(data.refresh_token)
                    )
                    if token and token.user_id == user.id and token.revoked_at is None:
                        token.revoked_at = now

        run_with_sqlite_retry(_tx)

    def change_password(
        self,
        session: Session,
        user: User,
        data: ChangePasswordRequest,
        ip_address: str | None,
        user_agent: str | None,
    ) -> None:
        if not verify_password(data.current_password, user.password_hash):
            raise AppException(400, ErrorCode.INVALID_CREDENTIALS, "Current password is incorrect")
        if data.current_password == data.new_password:
            raise AppException(
                400, ErrorCode.VALIDATION_ERROR, "New password must differ from current password"
            )

        new_hash = hash_password(data.new_password)

        def _tx() -> None:
            with begin_immediate(session):
                db_user = self.repo.get_user_by_id(session, user.id)
                if db_user is None:
                    raise AppException(404, ErrorCode.NOT_FOUND, "User not found")
                db_user.password_hash = new_hash
                db_user.must_change_password = False
                db_user.token_version += 1
                self.repo.revoke_all_user_tokens(session, db_user.id)
                self.logs.record_auth(
                    session,
                    user_id=db_user.id,
                    username=db_user.username,
                    event_type="PASSWORD_CHANGED",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )

        run_with_sqlite_retry(_tx)
