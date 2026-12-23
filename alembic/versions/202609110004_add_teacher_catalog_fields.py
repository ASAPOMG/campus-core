"""add teacher catalog fields and constraints

Revision ID: 202609110004
Revises: 202608090003
Create Date: 2026-09-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "202609110004"
down_revision: Union[str, None] = "202608090003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "teachers",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "teachers",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("uq_teachers_full_name_ci", "teachers", [sa.text("lower(full_name)")], unique=True)


def downgrade() -> None:
    op.drop_index("uq_teachers_full_name_ci", table_name="teachers")
    op.drop_column("teachers", "updated_at")
    op.drop_column("teachers", "is_active")
