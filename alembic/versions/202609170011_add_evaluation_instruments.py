"""add versioned evaluation instruments

Revision ID: 202609170011
Revises: 202609170010
Create Date: 2026-09-17
"""

from alembic import op
import sqlalchemy as sa


revision = "202609170011"
down_revision = "202609170010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_instruments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("name", name="uq_evaluation_instruments_name"),
    )
    op.create_table(
        "evaluation_instrument_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="DRAFT"),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["instrument_id"], ["evaluation_instruments.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("instrument_id", "version_number", name="uq_evaluation_instrument_version"),
        sa.UniqueConstraint("id", "instrument_id", name="uq_evaluation_version_instrument"),
        sa.CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')", name="ck_evaluation_instrument_versions_status"),
        sa.CheckConstraint("version_number >= 1", name="ck_evaluation_instrument_versions_number"),
    )
    op.create_table(
        "evaluation_dimensions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instrument_version_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.ForeignKeyConstraint(["instrument_version_id"], ["evaluation_instrument_versions.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("instrument_version_id", "display_order", name="uq_evaluation_dimension_order"),
        sa.UniqueConstraint("id", "instrument_version_id", name="uq_evaluation_dimension_version"),
        sa.CheckConstraint("display_order >= 1", name="ck_evaluation_dimension_order"),
    )
    op.create_table(
        "evaluation_scales",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instrument_version_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.ForeignKeyConstraint(["instrument_version_id"], ["evaluation_instrument_versions.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("instrument_version_id", "name", name="uq_evaluation_scale_name"),
        sa.UniqueConstraint("id", "instrument_version_id", name="uq_evaluation_scale_version"),
    )
    op.create_table(
        "evaluation_scale_options",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scale_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("numeric_value", sa.Integer(), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.ForeignKeyConstraint(["scale_id"], ["evaluation_scales.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("scale_id", "display_order", name="uq_evaluation_scale_option_order"),
        sa.CheckConstraint("display_order >= 1", name="ck_evaluation_scale_option_order"),
    )
    op.create_table(
        "evaluation_questions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instrument_version_id", sa.Integer(), nullable=False),
        sa.Column("dimension_id", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("question_type", sa.String(length=20), nullable=False),
        sa.Column("scale_id", sa.Integer(), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["instrument_version_id"], ["evaluation_instrument_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dimension_id", "instrument_version_id"], ["evaluation_dimensions.id", "evaluation_dimensions.instrument_version_id"], name="fk_evaluation_question_dimension_version"),
        sa.ForeignKeyConstraint(["scale_id", "instrument_version_id"], ["evaluation_scales.id", "evaluation_scales.instrument_version_id"], name="fk_evaluation_question_scale_version"),
        sa.UniqueConstraint("instrument_version_id", "display_order", name="uq_evaluation_question_order"),
        sa.CheckConstraint("display_order >= 1", name="ck_evaluation_question_order"),
        sa.CheckConstraint("question_type IN ('SCALE', 'OPEN_TEXT')", name="ck_evaluation_question_type"),
        sa.CheckConstraint("(question_type = 'SCALE' AND scale_id IS NOT NULL) OR (question_type = 'OPEN_TEXT' AND scale_id IS NULL)", name="ck_evaluation_question_scale_type"),
    )
    op.add_column("evaluation_campaigns", sa.Column("instrument_version_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_evaluation_campaigns_instrument_version",
        "evaluation_campaigns",
        "evaluation_instrument_versions",
        ["instrument_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("fk_evaluation_campaigns_instrument_version", "evaluation_campaigns", type_="foreignkey")
    op.drop_column("evaluation_campaigns", "instrument_version_id")
    op.drop_table("evaluation_questions")
    op.drop_table("evaluation_scale_options")
    op.drop_table("evaluation_scales")
    op.drop_table("evaluation_dimensions")
    op.drop_table("evaluation_instrument_versions")
    op.drop_table("evaluation_instruments")
