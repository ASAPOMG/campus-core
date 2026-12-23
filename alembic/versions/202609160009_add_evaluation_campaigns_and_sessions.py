"""add evaluation campaigns and anonymous sessions

Revision ID: 202609160009
Revises: 202609130008
Create Date: 2026-09-16
"""

from alembic import op
import sqlalchemy as sa


revision = "202609160009"
down_revision = "202609130008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_campaigns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("period_id", sa.Integer(), sa.ForeignKey("academic_periods.id"), nullable=False),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="DRAFT"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("starts_at < ends_at", name="ck_evaluation_campaigns_dates"),
        sa.CheckConstraint("status IN ('DRAFT', 'OPEN', 'CLOSED')", name="ck_evaluation_campaigns_status"),
    )
    op.create_index(
        "uq_evaluation_campaigns_open_period",
        "evaluation_campaigns",
        ["period_id"],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.create_table(
        "evaluation_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("evaluation_campaigns.id"), nullable=False),
        sa.Column("period_group_id", sa.Integer(), sa.ForeignKey("period_groups.id"), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="PREPARED"),
        sa.Column("prepared_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('PREPARED', 'IN_PROGRESS', 'COMPLETED', 'EXPIRED', 'CANCELLED')",
            name="ck_evaluation_sessions_status",
        ),
        sa.UniqueConstraint("token_hash", name="uq_evaluation_sessions_token_hash"),
    )


def downgrade() -> None:
    op.drop_table("evaluation_sessions")
    op.drop_index("uq_evaluation_campaigns_open_period", table_name="evaluation_campaigns")
    op.drop_table("evaluation_campaigns")
