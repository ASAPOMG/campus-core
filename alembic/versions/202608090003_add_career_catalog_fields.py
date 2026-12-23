"""add career catalog fields and constraints

Revision ID: 202608090003
Revises: 202608090002
Create Date: 2026-08-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "202608090003"
down_revision: Union[str, None] = "202608090002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "careers",
        "code",
        new_column_name="acronym",
        existing_type=sa.String(length=32),
        existing_nullable=True,
    )
    op.alter_column("careers", "acronym", existing_type=sa.String(length=32), nullable=False)
    op.add_column(
        "careers",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "careers",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("uq_careers_name_ci", "careers", [sa.text("lower(name)")], unique=True)
    op.create_index("uq_careers_acronym_ci", "careers", [sa.text("lower(acronym)")], unique=True)


def downgrade() -> None:
    op.drop_index("uq_careers_acronym_ci", table_name="careers")
    op.drop_index("uq_careers_name_ci", table_name="careers")
    op.drop_column("careers", "updated_at")
    op.drop_column("careers", "is_active")
    op.alter_column(
        "careers",
        "acronym",
        new_column_name="code",
        existing_type=sa.String(length=32),
        existing_nullable=False,
    )
