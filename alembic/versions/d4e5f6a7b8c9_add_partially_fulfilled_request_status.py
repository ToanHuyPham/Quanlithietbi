"""add_partially_fulfilled_request_status

Revision ID: d4e5f6a7b8c9
Revises: 1af64f841a2d
Create Date: 2026-11-29 22:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "1af64f841a2d"
depends_on: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLITE-SPECIFIC: rebuild requests & request_items tables to update CHECK constraints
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
                CONSTRAINT ck_requests_status CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'PARTIALLY_FULFILLED', 'FULFILLED', 'CANCELLED')),
                FOREIGN KEY(requester_id) REFERENCES users (id),
                FOREIGN KEY(reviewed_by_id) REFERENCES users (id)
            );
            """
        )
        op.execute(
            """
            INSERT INTO requests_new (
                requester_id, status, reason, reviewed_by_id, reviewed_at,
                reject_reason, version, id, created_at, updated_at, deleted_at
            )
            SELECT
                requester_id, status, reason, reviewed_by_id, reviewed_at,
                reject_reason, version, id, created_at, updated_at, deleted_at
            FROM requests;
            """
        )
        op.execute("DROP TABLE requests;")
        op.execute("ALTER TABLE requests_new RENAME TO requests;")
        op.execute("CREATE INDEX ix_requests_status_created ON requests (status, created_at);")
        op.execute("CREATE INDEX ix_requests_requester_created ON requests (requester_id, created_at);")

        op.execute(
            """
            CREATE TABLE request_items_new (
                request_id VARCHAR(36) NOT NULL,
                model_id VARCHAR(36) NOT NULL,
                quantity_requested INTEGER NOT NULL,
                quantity_fulfilled INTEGER NOT NULL,
                id VARCHAR(36) NOT NULL,
                created_at VARCHAR(32) NOT NULL,
                updated_at VARCHAR(32) NOT NULL,
                PRIMARY KEY (id),
                CONSTRAINT ck_request_items_qty_req_positive CHECK (quantity_requested >= 1),
                CONSTRAINT ck_request_items_qty_ful_non_negative CHECK (quantity_fulfilled >= 0),
                CONSTRAINT ck_request_items_qty_ful_lte_req CHECK (quantity_fulfilled <= quantity_requested),
                FOREIGN KEY(request_id) REFERENCES requests (id) ON DELETE CASCADE,
                FOREIGN KEY(model_id) REFERENCES device_models (id)
            );
            """
        )
        op.execute(
            """
            INSERT INTO request_items_new (
                request_id, model_id, quantity_requested, quantity_fulfilled, id, created_at, updated_at
            )
            SELECT
                request_id, model_id, quantity_requested, quantity_fulfilled, id, created_at, updated_at
            FROM request_items;
            """
        )
        op.execute("DROP TABLE request_items;")
        op.execute("ALTER TABLE request_items_new RENAME TO request_items;")
        op.execute("CREATE INDEX ix_request_items_request_id ON request_items (request_id);")
        op.execute("PRAGMA foreign_keys=ON;")
    else:
        op.drop_constraint("ck_requests_status", "requests", type_="check")
        op.create_check_constraint(
            "ck_requests_status",
            "requests",
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'PARTIALLY_FULFILLED', 'FULFILLED', 'CANCELLED')",
        )
        op.create_check_constraint(
            "ck_request_items_qty_ful_lte_req",
            "request_items",
            "quantity_fulfilled <= quantity_requested",
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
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
                CONSTRAINT ck_requests_status CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'FULFILLED', 'CANCELLED')),
                FOREIGN KEY(requester_id) REFERENCES users (id),
                FOREIGN KEY(reviewed_by_id) REFERENCES users (id)
            );
            """
        )
        op.execute(
            """
            INSERT INTO requests_old
            SELECT * FROM requests WHERE status != 'PARTIALLY_FULFILLED';
            """
        )
        op.execute("DROP TABLE requests;")
        op.execute("ALTER TABLE requests_old RENAME TO requests;")
        op.execute("CREATE INDEX ix_requests_status_created ON requests (status, created_at);")
        op.execute("CREATE INDEX ix_requests_requester_created ON requests (requester_id, created_at);")
        op.execute("PRAGMA foreign_keys=ON;")
    else:
        op.drop_constraint("ck_request_items_qty_ful_lte_req", "request_items", type_="check")
        op.drop_constraint("ck_requests_status", "requests", type_="check")
        op.create_check_constraint(
            "ck_requests_status",
            "requests",
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'FULFILLED', 'CANCELLED')",
        )
