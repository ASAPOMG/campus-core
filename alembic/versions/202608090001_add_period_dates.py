"""add academic period dates and single active constraint

Revision ID: 202608090001
Revises: 202608050001
Create Date: 2026-08-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "202608090001"
down_revision: Union[str, None] = "202608050001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable columns preserve any records created before the Periodos catalog existed.
    op.add_column("academic_periods", sa.Column("start_date", sa.Date(), nullable=True))
    op.add_column("academic_periods", sa.Column("end_date", sa.Date(), nullable=True))
    op.add_column(
        "academic_periods",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Retain the newest active record should a pre-catalog database contain more than one.
    op.execute(
        """
        UPDATE academic_periods
        SET is_active = false
        WHERE is_active = true
          AND id NOT IN (
            SELECT id FROM academic_periods WHERE is_active = true ORDER BY id DESC LIMIT 1
          )
        """
    )
    op.create_index(
        "uq_academic_periods_one_active",
        "academic_periods",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )


def downgrade() -> None:
    op.drop_index("uq_academic_periods_one_active", table_name="academic_periods")
    op.drop_column("academic_periods", "updated_at")
    op.drop_column("academic_periods", "end_date")
    op.drop_column("academic_periods", "start_date")
