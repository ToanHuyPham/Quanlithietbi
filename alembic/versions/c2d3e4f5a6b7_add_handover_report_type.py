"""add_handover_report_type

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-11-28 18:37:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.core.database


# revision identifiers, used by Alembic.
revision: str = "c2d3e4f5a6b7"
down_revision: Union[str, Sequence[str], None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("handover_reports", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("report_type", sa.String(length=16), nullable=False, server_default="TRANSFER")
        )
        batch_op.add_column(
            sa.Column("due_at", app.core.database.UTCDateTime(length=32), nullable=True)
        )
        batch_op.create_check_constraint(
            "ck_handover_reports_type", "report_type IN ('TRANSFER', 'LOAN')"
        )


def downgrade() -> None:
    with op.batch_alter_table("handover_reports", schema=None) as batch_op:
        batch_op.drop_constraint("ck_handover_reports_type", type_="check")
        batch_op.drop_column("due_at")
        batch_op.drop_column("report_type")
