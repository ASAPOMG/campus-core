"""harden academic period constraints

Revision ID: 202608090002
Revises: 202608090001
Create Date: 2026-08-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "202608090002"
down_revision: Union[str, None] = "202608090001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("academic_periods", "start_date", existing_type=sa.Date(), nullable=False)
    op.alter_column("academic_periods", "end_date", existing_type=sa.Date(), nullable=False)
    op.create_index(
        "uq_academic_periods_name_ci",
        "academic_periods",
        [sa.text("lower(name)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_academic_periods_name_ci", table_name="academic_periods")
    op.alter_column("academic_periods", "end_date", existing_type=sa.Date(), nullable=True)
    op.alter_column("academic_periods", "start_date", existing_type=sa.Date(), nullable=True)
