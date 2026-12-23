"""Explicit GROUP coordination, immutable used coverage, limited audit and TV.

Revision ID: 202610260017
Revises: 202610260016
"""
from alembic import op
import sqlalchemy as sa

revision = "202610260017"
down_revision = "202610260016"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_groups_shift", "groups", type_="check")
    op.create_check_constraint("ck_groups_shift", "groups", "shift IN ('TM', 'TV', 'TS')")
    op.add_column("edc_coordinator_coverages", sa.Column("scope", sa.String(20), nullable=False, server_default="LEGACY_CAREER"))
    op.add_column("edc_coordinator_coverages", sa.Column("period_group_id", sa.Integer, nullable=True))
    op.create_foreign_key("fk_edc_coverage_period_group", "edc_coordinator_coverages", "period_groups", ["period_group_id"], ["id"], ondelete="RESTRICT")
    for field in ("career_id", "period_id"):
        op.alter_column("edc_coordinator_coverages", field, nullable=True)
    op.drop_constraint("uq_edc_coordinator_coverage", "edc_coordinator_coverages", type_="unique")
    op.create_check_constraint("ck_edc_coverage_scope", "edc_coordinator_coverages",
        "(scope = 'LEGACY_CAREER' AND career_id IS NOT NULL AND period_id IS NOT NULL AND period_group_id IS NULL) OR (scope = 'GROUP' AND period_group_id IS NOT NULL AND career_id IS NULL AND period_id IS NULL)")
    op.create_index("uq_edc_active_group_coverage", "edc_coordinator_coverages", ["period_group_id"], unique=True, postgresql_where=sa.text("is_active AND scope = 'GROUP'"))
    op.create_index("uq_edc_active_legacy_coverage", "edc_coordinator_coverages", ["coordinator_id", "career_id", "period_id"], unique=True, postgresql_where=sa.text("is_active AND scope = 'LEGACY_CAREER'"))
    op.add_column("edc_campaign_extensions", sa.Column("coordinator_scope", sa.String(20), nullable=False, server_default="LEGACY_CAREER"))
    op.create_check_constraint("ck_edc_campaign_coordinator_scope", "edc_campaign_extensions", "coordinator_scope IN ('LEGACY_CAREER', 'GROUP')")
    op.create_table("edc_coordinator_coverage_audits",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("operator_id", sa.Integer, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("old_coverage_id", sa.Integer, sa.ForeignKey("edc_coordinator_coverages.id", ondelete="RESTRICT")),
        sa.Column("new_coverage_id", sa.Integer, sa.ForeignKey("edc_coordinator_coverages.id", ondelete="RESTRICT")),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("action IN ('CREATE', 'REPLACE', 'DEACTIVATE')", name="ck_edc_coverage_audit_action"),
        sa.CheckConstraint("char_length(btrim(reason)) BETWEEN 1 AND 500", name="ck_edc_coverage_audit_reason"),
        sa.CheckConstraint("(action = 'CREATE' AND old_coverage_id IS NULL AND new_coverage_id IS NOT NULL) OR (action = 'REPLACE' AND old_coverage_id IS NOT NULL AND new_coverage_id IS NOT NULL) OR (action = 'DEACTIVATE' AND old_coverage_id IS NOT NULL AND new_coverage_id IS NULL)", name="ck_edc_coverage_audit_links"))
    op.execute("""CREATE FUNCTION edc_guard_used_coverage() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM edc_coordinator_responses WHERE coverage_id = OLD.id) THEN
        IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Referenced coverage cannot be deleted'; END IF;
        IF ROW(NEW.coordinator_id,NEW.scope,NEW.career_id,NEW.period_id,NEW.period_group_id)
           IS DISTINCT FROM ROW(OLD.coordinator_id,OLD.scope,OLD.career_id,OLD.period_id,OLD.period_group_id)
        THEN RAISE EXCEPTION 'Used coverage identity is immutable'; END IF;
      END IF;
      IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
      RETURN NEW;
    END $$""")
    op.execute("CREATE TRIGGER edc_used_coverage_guard BEFORE UPDATE OR DELETE ON edc_coordinator_coverages FOR EACH ROW EXECUTE FUNCTION edc_guard_used_coverage()")
    op.execute("""CREATE FUNCTION edc_guard_campaign_coordination() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE target integer;
    BEGIN
      IF TG_OP = 'DELETE' THEN target := OLD.campaign_id; ELSE target := NEW.campaign_id; END IF;
      IF TG_OP = 'UPDATE' AND NEW.campaign_id IS DISTINCT FROM OLD.campaign_id THEN
        RAISE EXCEPTION 'Campaign extension cannot change identity';
      END IF;
      IF EXISTS (SELECT 1 FROM evaluation_sessions s WHERE s.campaign_id=target
        AND (s.started_at IS NOT NULL OR EXISTS (SELECT 1 FROM evaluation_responses r WHERE r.evaluation_session_id=s.id)
          OR EXISTS (SELECT 1 FROM edc_coordinator_responses r WHERE r.session_id=s.id))) THEN
        IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Started campaign coordination cannot be removed'; END IF;
        IF TG_OP = 'INSERT' THEN
          IF NEW.coordinator_version_id IS NOT NULL OR NEW.coordinator_scope <> 'LEGACY_CAREER' THEN
            RAISE EXCEPTION 'Started campaign coordination is immutable';
          END IF;
        ELSIF ROW(NEW.coordinator_version_id,NEW.coordinator_scope) IS DISTINCT FROM ROW(OLD.coordinator_version_id,OLD.coordinator_scope) THEN
          RAISE EXCEPTION 'Started campaign coordination is immutable';
        END IF;
      END IF;
      IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
      RETURN NEW;
    END $$""")
    op.execute("CREATE TRIGGER edc_campaign_coordination_guard BEFORE INSERT OR UPDATE OR DELETE ON edc_campaign_extensions FOR EACH ROW EXECUTE FUNCTION edc_guard_campaign_coordination()")
    op.execute("""CREATE FUNCTION edc_guard_coverage_audit() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN RAISE EXCEPTION 'Coverage audit is append-only'; END $$""")
    op.execute("CREATE TRIGGER edc_coverage_audit_guard BEFORE UPDATE OR DELETE ON edc_coordinator_coverage_audits FOR EACH ROW EXECUTE FUNCTION edc_guard_coverage_audit()")


def downgrade():
    connection = op.get_bind()
    checks = ["SELECT EXISTS (SELECT 1 FROM groups WHERE shift='TV')",
        "SELECT EXISTS (SELECT 1 FROM edc_coordinator_coverages WHERE scope='GROUP')",
        "SELECT EXISTS (SELECT 1 FROM edc_campaign_extensions WHERE coordinator_scope='GROUP')",
        "SELECT EXISTS (SELECT 1 FROM edc_coordinator_coverage_audits)",
        "SELECT EXISTS (SELECT 1 FROM edc_coordinator_coverages GROUP BY coordinator_id,career_id,period_id HAVING count(*)>1)"]
    if any(connection.scalar(sa.text(query)) for query in checks):
        raise RuntimeError("Hay datos GROUP, TV o auditoría; no se eliminarán. Restaurar en un destino independiente.")
    for trigger, table, function in (
        ("edc_used_coverage_guard", "edc_coordinator_coverages", "edc_guard_used_coverage"),
        ("edc_campaign_coordination_guard", "edc_campaign_extensions", "edc_guard_campaign_coordination"),
        ("edc_coverage_audit_guard", "edc_coordinator_coverage_audits", "edc_guard_coverage_audit")):
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"DROP FUNCTION {function}()")
    op.drop_table("edc_coordinator_coverage_audits")
    op.drop_constraint("ck_edc_campaign_coordinator_scope", "edc_campaign_extensions", type_="check")
    op.drop_column("edc_campaign_extensions", "coordinator_scope")
    op.drop_index("uq_edc_active_group_coverage", table_name="edc_coordinator_coverages")
    op.drop_index("uq_edc_active_legacy_coverage", table_name="edc_coordinator_coverages")
    op.drop_constraint("ck_edc_coverage_scope", "edc_coordinator_coverages", type_="check")
    op.drop_constraint("fk_edc_coverage_period_group", "edc_coordinator_coverages", type_="foreignkey")
    op.drop_column("edc_coordinator_coverages", "period_group_id")
    op.drop_column("edc_coordinator_coverages", "scope")
    for field in ("career_id", "period_id"):
        op.alter_column("edc_coordinator_coverages", field, nullable=False)
    op.create_unique_constraint("uq_edc_coordinator_coverage", "edc_coordinator_coverages", ["coordinator_id", "career_id", "period_id"])
    op.drop_constraint("ck_groups_shift", "groups", type_="check")
    op.create_check_constraint("ck_groups_shift", "groups", "shift IN ('TM', 'TS')")
