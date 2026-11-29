from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.modules.auth.models import RefreshToken
from app.modules.users.models import User


class AuthRepository:
    def get_user_by_username(self, session: Session, username: str) -> User | None:
        return session.scalar(
            select(User).where(User.username == username, User.deleted_at.is_(None))
        )

    def get_user_by_id(self, session: Session, user_id: str) -> User | None:
        return session.scalar(select(User).where(User.id == user_id, User.deleted_at.is_(None)))

    def create_refresh_token(self, session: Session, token: RefreshToken) -> RefreshToken:
        session.add(token)
        return token

    def get_refresh_token_by_hash(self, session: Session, token_hash: str) -> RefreshToken | None:
        return session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))

    def revoke_all_user_tokens(self, session: Session, user_id: str) -> None:
        now = utc_now()
        session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now, updated_at=now)
        )
