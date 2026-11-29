"""uq_handover_one_pending_per_device

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-11-29 22:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # SQLITE-SPECIFIC: partial unique index supported in SQLite >= 3.8.0 and PostgreSQL
    op.create_index(
        "uq_handover_one_pending_per_device",
        "handover_reports",
        ["device_id"],
        unique=True,
        sqlite_where=sa.text("status = 'PENDING_CONFIRM'"),
        postgresql_where=sa.text("status = 'PENDING_CONFIRM'"),
    )


def downgrade() -> None:
    op.drop_index("uq_handover_one_pending_per_device", table_name="handover_reports")
