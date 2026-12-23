"""Explicit parallel group sections; preserve all existing identities.

Revision ID: 202611170020
Revises: 202611080019
"""
from alembic import op
import sqlalchemy as sa

revision = "202611170020"
down_revision = "202611080019"
branch_labels = None
depends_on = None


def upgrade():
    # Same gate/order as catalog writers; no data repair or code regeneration.
    op.execute("SELECT pg_advisory_xact_lock(202610130002)")
    op.add_column("groups", sa.Column("section_code", sa.String(4), nullable=False, server_default=""))
    op.create_check_constraint("ck_groups_section_code", "groups", "section_code IN ('', 'UNO', 'DOS', 'TRES')")
    op.drop_constraint("uq_groups_career_level_shift", "groups", type_="unique")
    op.create_unique_constraint("uq_groups_career_level_shift_section", "groups",
                                ["career_id", "level_number", "shift", "section_code"])


def downgrade():
    op.execute("SELECT pg_advisory_xact_lock(202610130002)")
    # Freeze writers (including nonparticipating SQL) before the preflight.
    op.execute("LOCK TABLE groups IN ACCESS EXCLUSIVE MODE")
    # Conservative return: even one explicit section carries institutional
    # meaning that old code cannot preserve. No silent section erasure.
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM groups WHERE section_code <> '')")):
        raise RuntimeError("Retorno bloqueado: existen grupos con sección explícita/paralelos; se requiere una decisión institucional, sin borrar ni fusionar grupos.")
    op.drop_constraint("uq_groups_career_level_shift_section", "groups", type_="unique")
    op.create_unique_constraint("uq_groups_career_level_shift", "groups", ["career_id", "level_number", "shift"])
    op.drop_constraint("ck_groups_section_code", "groups", type_="check")
    op.drop_column("groups", "section_code")
