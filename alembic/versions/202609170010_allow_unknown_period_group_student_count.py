"""allow unknown period group student counts

Revision ID: 202609170010
Revises: 202609160009
Create Date: 2026-09-17
"""

from alembic import op
import sqlalchemy as sa


revision = "202609170010"
down_revision = "202609160009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_period_groups_student_count", "period_groups", type_="check")
    op.alter_column("period_groups", "student_count", existing_type=sa.Integer(), nullable=True)
    op.create_check_constraint(
        "ck_period_groups_student_count",
        "period_groups",
        "student_count IS NULL OR student_count >= 0",
    )


def downgrade() -> None:
    op.execute("UPDATE period_groups SET student_count = 0 WHERE student_count IS NULL")
    op.drop_constraint("ck_period_groups_student_count", "period_groups", type_="check")
    op.alter_column("period_groups", "student_count", existing_type=sa.Integer(), nullable=False)
    op.create_check_constraint("ck_period_groups_student_count", "period_groups", "student_count >= 0")
