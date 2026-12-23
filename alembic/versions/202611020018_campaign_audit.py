"""Append-only administrative campaign audit, no capture/history mutation."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision='202611020018'
down_revision='202610260017'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('edc_campaign_audits',sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('campaign_id',sa.Integer,sa.ForeignKey('evaluation_campaigns.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('operator_id',sa.Integer,sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('action',sa.String(40),nullable=False),sa.Column('before',postgresql.JSONB,nullable=False),
        sa.Column('after',postgresql.JSONB,nullable=False),sa.Column('request_key',sa.String(64),unique=True),
        sa.Column('created_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False))
    op.create_index('ix_edc_campaign_audits_campaign_id','edc_campaign_audits',['campaign_id'])
    op.execute("CREATE FUNCTION edc_guard_campaign_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Campaign audit is append-only'; END $$")
    op.execute('CREATE TRIGGER edc_campaign_audit_guard BEFORE UPDATE OR DELETE ON edc_campaign_audits FOR EACH ROW EXECUTE FUNCTION edc_guard_campaign_audit()')


def downgrade():
    if op.get_bind().scalar(sa.text('SELECT EXISTS(SELECT 1 FROM edc_campaign_audits)')):
        raise RuntimeError('Campaign audit exists; no destructive downgrade is allowed')
    op.execute('DROP TRIGGER edc_campaign_audit_guard ON edc_campaign_audits')
    op.execute('DROP FUNCTION edc_guard_campaign_audit()')
    op.drop_table('edc_campaign_audits')
