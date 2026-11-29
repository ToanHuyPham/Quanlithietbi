"""partial_unique_users

Revision ID: b1c2d3e4f5a6
Revises: 60091964d185
Create Date: 2026-11-28 02:22:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, Sequence[str], None] = "60091964d185"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLITE-SPECIFIC: rebuild users table to replace global UNIQUE(username/email)
        # with partial unique indexes WHERE deleted_at IS NULL
        op.execute("PRAGMA foreign_keys=OFF;")
        op.execute(
            """
            CREATE TABLE users_new (
                username VARCHAR(64) NOT NULL,
                email VARCHAR(255) NOT NULL,
                full_name VARCHAR(120) NOT NULL,
                date_of_birth DATE,
                joined_at DATE,
                phone VARCHAR(32),
                department VARCHAR(100),
                password_hash VARCHAR(255) NOT NULL,
                role VARCHAR(16) NOT NULL,
                is_active BOOLEAN NOT NULL,
                must_change_password BOOLEAN NOT NULL,
                token_version INTEGER NOT NULL,
                locked_until VARCHAR(32),
                version INTEGER NOT NULL,
                id VARCHAR(36) NOT NULL,
                created_at VARCHAR(32) NOT NULL,
                updated_at VARCHAR(32) NOT NULL,
                deleted_at VARCHAR(32),
                PRIMARY KEY (id),
                CONSTRAINT ck_users_role CHECK (role IN ('ADMIN', 'USER'))
            );
            """
        )
        op.execute(
            """
            INSERT INTO users_new (
                username, email, full_name, date_of_birth, joined_at, phone, department,
                password_hash, role, is_active, must_change_password, token_version,
                locked_until, version, id, created_at, updated_at, deleted_at
            )
            SELECT
                username, email, full_name, date_of_birth, joined_at, phone, department,
                password_hash, role, is_active, must_change_password, token_version,
                locked_until, version, id, created_at, updated_at, deleted_at
            FROM users;
            """
        )
        op.execute("DROP TABLE users;")
        op.execute("ALTER TABLE users_new RENAME TO users;")
        op.execute("CREATE INDEX ix_users_role_active ON users (role, is_active);")
        op.execute(
            "CREATE UNIQUE INDEX uq_users_username_active ON users (username) WHERE deleted_at IS NULL;"
        )
        op.execute(
            "CREATE UNIQUE INDEX uq_users_email_active ON users (email) WHERE deleted_at IS NULL;"
        )
        op.execute("PRAGMA foreign_keys=ON;")
    else:
        op.create_index(
            "uq_users_username_active",
            "users",
            ["username"],
            unique=True,
            postgresql_where=sa.text("deleted_at IS NULL"),
        )
        op.create_index(
            "uq_users_email_active",
            "users",
            ["email"],
            unique=True,
            postgresql_where=sa.text("deleted_at IS NULL"),
        )


def downgrade() -> None:
    op.drop_index("uq_users_email_active", table_name="users")
    op.drop_index("uq_users_username_active", table_name="users")
