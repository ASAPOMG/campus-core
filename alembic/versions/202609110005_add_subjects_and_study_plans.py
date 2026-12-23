"""add subjects and study plans

Revision ID: 202609110005
Revises: 202609110004
Create Date: 2026-09-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "202609110005"
down_revision: Union[str, None] = "202609110004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "careers",
        sa.Column("academic_period_type", sa.String(length=20), nullable=False, server_default="CUATRIMESTRAL"),
    )
    op.add_column("careers", sa.Column("total_levels", sa.Integer(), nullable=False, server_default="1"))
    op.create_check_constraint(
        "ck_careers_academic_period_type",
        "careers",
        "academic_period_type IN ('CUATRIMESTRAL', 'SEMESTRAL')",
    )
    op.create_check_constraint("ck_careers_total_levels", "careers", "total_levels >= 1")

    op.add_column("subjects", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column(
        "subjects",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("uq_subjects_name_ci", "subjects", [sa.text("lower(name)")], unique=True)

    op.create_table(
        "study_plans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("career_id", sa.Integer(), sa.ForeignKey("careers.id"), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "uq_study_plans_career_name_ci",
        "study_plans",
        ["career_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_index(
        "uq_study_plans_active_career",
        "study_plans",
        ["career_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )

    op.create_table(
        "study_plan_subjects",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("study_plan_id", sa.Integer(), sa.ForeignKey("study_plans.id"), nullable=False),
        sa.Column("subject_id", sa.Integer(), sa.ForeignKey("subjects.id"), nullable=False),
        sa.Column("level_number", sa.Integer(), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("level_number >= 1", name="ck_study_plan_subject_level_number"),
        sa.CheckConstraint("display_order >= 1", name="ck_study_plan_subject_display_order"),
        sa.UniqueConstraint(
            "study_plan_id", "subject_id", "level_number", name="uq_study_plan_subject_level"
        ),
        sa.UniqueConstraint(
            "study_plan_id", "level_number", "display_order", name="uq_study_plan_level_display_order"
        ),
    )


def downgrade() -> None:
    op.drop_table("study_plan_subjects")
    op.drop_index("uq_study_plans_active_career", table_name="study_plans")
    op.drop_index("uq_study_plans_career_name_ci", table_name="study_plans")
    op.drop_table("study_plans")
    op.drop_index("uq_subjects_name_ci", table_name="subjects")
    op.drop_column("subjects", "updated_at")
    op.drop_column("subjects", "is_active")
    op.drop_constraint("ck_careers_total_levels", "careers", type_="check")
    op.drop_constraint("ck_careers_academic_period_type", "careers", type_="check")
    op.drop_column("careers", "total_levels")
    op.drop_column("careers", "academic_period_type")
