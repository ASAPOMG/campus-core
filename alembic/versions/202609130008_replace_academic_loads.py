"""replace legacy academic loads with academic assignments

Revision ID: 202609130008
Revises: 202609130007
Create Date: 2026-09-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "202609130008"
down_revision: Union[str, None] = "202609130007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Preserve the unused legacy schema without exposing it through application models or routes.
    op.rename_table("academic_loads", "legacy_academic_loads")
    op.create_table(
        "academic_assignments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("period_group_id", sa.Integer(), sa.ForeignKey("period_groups.id"), nullable=False),
        sa.Column("subject_id", sa.Integer(), sa.ForeignKey("subjects.id"), nullable=False),
        sa.Column("teacher_id", sa.Integer(), sa.ForeignKey("teachers.id"), nullable=True),
        sa.Column("weekly_hours", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "weekly_hours IS NULL OR weekly_hours > 0",
            name="ck_academic_assignments_weekly_hours",
        ),
        sa.UniqueConstraint(
            "period_group_id",
            "subject_id",
            name="uq_academic_assignments_period_group_subject",
        ),
    )


def downgrade() -> None:
    op.drop_table("academic_assignments")
    op.rename_table("legacy_academic_loads", "academic_loads")
