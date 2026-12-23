"""Opt-in coordinator capture, final comment and proposal publication gate.

Revision ID: 202610260016
Revises: 202610220015
"""
from alembic import op
import sqlalchemy as sa

revision = "202610260016"
down_revision = "202610220015"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("edc_coordinators",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("full_name", sa.String(180), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False))
    op.create_table("edc_coordinator_coverages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("coordinator_id", sa.Integer, sa.ForeignKey("edc_coordinators.id"), nullable=False),
        sa.Column("career_id", sa.Integer, sa.ForeignKey("careers.id"), nullable=False),
        sa.Column("period_id", sa.Integer, sa.ForeignKey("academic_periods.id"), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False),
        sa.UniqueConstraint("coordinator_id", "career_id", "period_id", name="uq_edc_coordinator_coverage"))
    op.create_table("edc_instrument_proposals",
        sa.Column("version_id", sa.Integer, sa.ForeignKey("evaluation_instrument_versions.id"), primary_key=True),
        sa.Column("ratified", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("required_decision", sa.Boolean))
    op.create_table("edc_campaign_extensions",
        sa.Column("campaign_id", sa.Integer, sa.ForeignKey("evaluation_campaigns.id"), primary_key=True),
        sa.Column("coordinator_version_id", sa.Integer, sa.ForeignKey("evaluation_instrument_versions.id")),
        sa.Column("comment_enabled", sa.Boolean, nullable=False, server_default=sa.false()))
    op.create_table("edc_session_extensions",
        sa.Column("session_id", sa.Integer, sa.ForeignKey("evaluation_sessions.id"), primary_key=True),
        sa.Column("comment_enabled", sa.Boolean, nullable=False),
        sa.Column("comment", sa.Text),
        sa.CheckConstraint("comment IS NULL OR char_length(comment) <= 500", name="ck_edc_comment_length"))
    op.create_table("edc_coordinator_responses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("evaluation_sessions.id"), nullable=False, unique=True),
        sa.Column("coverage_id", sa.Integer, sa.ForeignKey("edc_coordinator_coverages.id"), nullable=False),
        sa.Column("coordinator_id", sa.Integer, sa.ForeignKey("edc_coordinators.id"), nullable=False),
        sa.Column("instrument_version_id", sa.Integer, sa.ForeignKey("evaluation_instrument_versions.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)))
    op.create_table("edc_coordinator_answers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("response_id", sa.Integer, sa.ForeignKey("edc_coordinator_responses.id"), nullable=False),
        sa.Column("question_id", sa.Integer, sa.ForeignKey("evaluation_questions.id"), nullable=False),
        sa.Column("scale_option_id", sa.Integer, sa.ForeignKey("evaluation_scale_options.id"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("response_id", "question_id", name="uq_edc_coordinator_answer"))


def downgrade():
    names = ("edc_coordinator_answers", "edc_coordinator_responses", "edc_session_extensions",
        "edc_campaign_extensions", "edc_instrument_proposals", "edc_coordinator_coverages", "edc_coordinators")
    connection = op.get_bind()
    if any(connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {name})")).scalar() for name in names):
        raise RuntimeError("Hay datos de la extension; restaurar en otro destino, no eliminar historicos.")
    for name in names:
        op.drop_table(name)
