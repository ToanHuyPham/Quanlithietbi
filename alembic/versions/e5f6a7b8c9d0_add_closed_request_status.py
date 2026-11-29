"""add_closed_request_status

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-11-29 22:32:30.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLITE-SPECIFIC: rebuild requests table to add CLOSED to CHECK constraint
        op.execute("PRAGMA foreign_keys=OFF;")
        op.execute(
            """
            CREATE TABLE requests_new (
                requester_id VARCHAR(36) NOT NULL,
                status VARCHAR(20) NOT NULL,
                reason TEXT NOT NULL,
                reviewed_by_id VARCHAR(36),
                reviewed_at VARCHAR(32),
                reject_reason TEXT,
                version INTEGER NOT NULL,
                id VARCHAR(36) NOT NULL,
                created_at VARCHAR(32) NOT NULL,
                updated_at VARCHAR(32) NOT NULL,
                deleted_at VARCHAR(32),
                PRIMARY KEY (id),
                CONSTRAINT ck_requests_status CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'PARTIALLY_FULFILLED', 'FULFILLED', 'CLOSED', 'CANCELLED')),
                FOREIGN KEY(requester_id) REFERENCES users (id),
                FOREIGN KEY(reviewed_by_id) REFERENCES users (id)
            );
            """
        )
        op.execute("INSERT INTO requests_new SELECT * FROM requests;")
        op.execute("DROP TABLE requests;")
        op.execute("ALTER TABLE requests_new RENAME TO requests;")
        op.execute("CREATE INDEX ix_requests_status_created ON requests (status, created_at);")
        op.execute("CREATE INDEX ix_requests_requester_created ON requests (requester_id, created_at);")
        op.execute("PRAGMA foreign_keys=ON;")
    else:
        op.drop_constraint("ck_requests_status", "requests", type_="check")
        op.create_check_constraint(
            "ck_requests_status",
            "requests",
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'PARTIALLY_FULFILLED', 'FULFILLED', 'CLOSED', 'CANCELLED')",
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLITE-SPECIFIC: rebuild table to restore old CHECK constraint.
        # Lossy mapping: CLOSED -> FULFILLED so existing CLOSED rows remain valid after downgrade.
        op.execute("PRAGMA foreign_keys=OFF;")
        op.execute(
            """
            CREATE TABLE requests_old (
                requester_id VARCHAR(36) NOT NULL,
                status VARCHAR(20) NOT NULL,
                reason TEXT NOT NULL,
                reviewed_by_id VARCHAR(36),
                reviewed_at VARCHAR(32),
                reject_reason TEXT,
                version INTEGER NOT NULL,
                id VARCHAR(36) NOT NULL,
                created_at VARCHAR(32) NOT NULL,
                updated_at VARCHAR(32) NOT NULL,
                deleted_at VARCHAR(32),
                PRIMARY KEY (id),
                CONSTRAINT ck_requests_status CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'PARTIALLY_FULFILLED', 'FULFILLED', 'CANCELLED')),
                FOREIGN KEY(requester_id) REFERENCES users (id),
                FOREIGN KEY(reviewed_by_id) REFERENCES users (id)
            );
            """
        )
        op.execute(
            """
            INSERT INTO requests_old (
                requester_id, status, reason, reviewed_by_id, reviewed_at,
                reject_reason, version, id, created_at, updated_at, deleted_at
            )
            SELECT
                requester_id,
                CASE WHEN status = 'CLOSED' THEN 'FULFILLED' ELSE status END,
                reason, reviewed_by_id, reviewed_at,
                reject_reason, version, id, created_at, updated_at, deleted_at
            FROM requests;
            """
        )
        op.execute("DROP TABLE requests;")
        op.execute("ALTER TABLE requests_old RENAME TO requests;")
        op.execute("CREATE INDEX ix_requests_status_created ON requests (status, created_at);")
        op.execute("CREATE INDEX ix_requests_requester_created ON requests (requester_id, created_at);")
        op.execute("PRAGMA foreign_keys=ON;")
    else:
        # Lossy mapping: CLOSED -> FULFILLED before restoring narrower CHECK constraint
        op.execute("UPDATE requests SET status = 'FULFILLED' WHERE status = 'CLOSED';")
        op.drop_constraint("ck_requests_status", "requests", type_="check")
        op.create_check_constraint(
            "ck_requests_status",
            "requests",
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'PARTIALLY_FULFILLED', 'FULFILLED', 'CANCELLED')",
        )
