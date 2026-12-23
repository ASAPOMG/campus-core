"""add structural group catalog

Revision ID: 202609130006
Revises: 202609110005
Create Date: 2026-09-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "202609130006"
down_revision: Union[str, None] = "202609110005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("groups_name_key", "groups", type_="unique")
    op.drop_column("groups", "name")
    op.alter_column("groups", "career_id", existing_type=sa.Integer(), nullable=False)
    op.add_column("groups", sa.Column("level_number", sa.Integer(), nullable=False))
    op.add_column("groups", sa.Column("shift", sa.String(length=2), nullable=False))
    op.add_column("groups", sa.Column("code", sa.String(length=80), nullable=False))
    op.add_column("groups", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column(
        "groups",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_check_constraint("ck_groups_level_number", "groups", "level_number >= 1")
    op.create_check_constraint("ck_groups_shift", "groups", "shift IN ('TM', 'TS')")
    op.create_unique_constraint("uq_groups_code", "groups", ["code"])
    op.create_unique_constraint(
        "uq_groups_career_level_shift", "groups", ["career_id", "level_number", "shift"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_groups_career_level_shift", "groups", type_="unique")
    op.drop_constraint("uq_groups_code", "groups", type_="unique")
    op.drop_constraint("ck_groups_shift", "groups", type_="check")
    op.drop_constraint("ck_groups_level_number", "groups", type_="check")
    op.drop_column("groups", "updated_at")
    op.drop_column("groups", "is_active")
    op.drop_column("groups", "code")
    op.drop_column("groups", "shift")
    op.drop_column("groups", "level_number")
    op.alter_column("groups", "career_id", existing_type=sa.Integer(), nullable=True)
    op.add_column("groups", sa.Column("name", sa.String(length=80), nullable=False))
    op.create_unique_constraint("groups_name_key", "groups", ["name"])
