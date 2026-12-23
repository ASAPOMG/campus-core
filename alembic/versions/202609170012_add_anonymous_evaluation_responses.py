"""add anonymous evaluation responses and answers

Revision ID: 202609170012
Revises: 202609170011
Create Date: 2026-09-17
"""

from alembic import op
import sqlalchemy as sa


revision = "202609170012"
down_revision = "202609170011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_academic_assignment_period_group", "academic_assignments", ["id", "period_group_id"]
    )
    op.create_unique_constraint(
        "uq_evaluation_session_period_group", "evaluation_sessions", ["id", "period_group_id"]
    )
    op.create_table(
        "evaluation_responses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("evaluation_session_id", sa.Integer(), nullable=False),
        sa.Column("academic_assignment_id", sa.Integer(), nullable=False),
        sa.Column("period_group_id", sa.Integer(), nullable=False),
        sa.Column("instrument_version_id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["evaluation_session_id"], ["evaluation_sessions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["academic_assignment_id"], ["academic_assignments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["period_group_id"], ["period_groups.id"]),
        sa.ForeignKeyConstraint(["instrument_version_id"], ["evaluation_instrument_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["evaluation_session_id", "period_group_id"], ["evaluation_sessions.id", "evaluation_sessions.period_group_id"], name="fk_evaluation_response_session_period_group"),
        sa.ForeignKeyConstraint(["academic_assignment_id", "period_group_id"], ["academic_assignments.id", "academic_assignments.period_group_id"], name="fk_evaluation_response_assignment_period_group"),
        sa.UniqueConstraint("evaluation_session_id", "academic_assignment_id", name="uq_evaluation_response_session_assignment"),
        sa.CheckConstraint("completed_at IS NULL OR started_at IS NOT NULL", name="ck_evaluation_response_completion_started"),
    )
    op.create_table(
        "evaluation_answers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("evaluation_response_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("scale_option_id", sa.Integer(), nullable=True),
        sa.Column("text_value", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["evaluation_response_id"], ["evaluation_responses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["question_id"], ["evaluation_questions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["scale_option_id"], ["evaluation_scale_options.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("evaluation_response_id", "question_id", name="uq_evaluation_answer_response_question"),
        sa.CheckConstraint("NOT (scale_option_id IS NOT NULL AND text_value IS NOT NULL)", name="ck_evaluation_answer_single_value"),
        sa.CheckConstraint("text_value IS NULL OR char_length(text_value) <= 2000", name="ck_evaluation_answer_text_length"),
    )


def downgrade() -> None:
    op.drop_table("evaluation_answers")
    op.drop_table("evaluation_responses")
    op.drop_constraint("uq_evaluation_session_period_group", "evaluation_sessions", type_="unique")
    op.drop_constraint("uq_academic_assignment_period_group", "academic_assignments", type_="unique")
