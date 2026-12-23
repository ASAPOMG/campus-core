"""EDC declared access and replacement history; disabled until explicitly configured.

Revision ID: 202610220015
Revises: 202610210014
"""
from alembic import op
import sqlalchemy as sa

revision='202610220015'
down_revision='202610210014'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('edc_entry_campaigns',sa.Column('campaign_id',sa.Integer,sa.ForeignKey('evaluation_campaigns.id'),primary_key=True),
        sa.Column('key_check',sa.String(64),nullable=False),sa.Column('enabled',sa.Boolean,nullable=False,server_default=sa.false()))
    op.create_table('edc_entry_groups',sa.Column('campaign_id',sa.Integer,sa.ForeignKey('edc_entry_campaigns.campaign_id'),primary_key=True),
        sa.Column('period_group_id',sa.Integer,sa.ForeignKey('period_groups.id'),primary_key=True))
    op.create_table('edc_participations',sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('campaign_id',sa.Integer,sa.ForeignKey('edc_entry_campaigns.campaign_id'),nullable=False),
        sa.Column('fingerprint',sa.String(64),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.UniqueConstraint('campaign_id','fingerprint',name='uq_edc_participation_identity'),
        sa.CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'",name='ck_edc_fingerprint'))
    op.create_table('edc_participation_attempts',sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('participation_id',sa.Integer,sa.ForeignKey('edc_participations.id'),nullable=False),
        sa.Column('session_id',sa.Integer,sa.ForeignKey('evaluation_sessions.id'),nullable=False,unique=True),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.Column('invalidated_at',sa.DateTime(timezone=True)))
    op.create_index('uq_edc_usable_attempt','edc_participation_attempts',['participation_id'],unique=True,postgresql_where=sa.text('invalidated_at IS NULL'))
    op.create_table('edc_participation_audits',sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('participation_id',sa.Integer,sa.ForeignKey('edc_participations.id'),nullable=False),
        sa.Column('operator_id',sa.Integer,sa.ForeignKey('users.id'),nullable=False),
        sa.Column('old_attempt_id',sa.Integer,sa.ForeignKey('edc_participation_attempts.id'),nullable=False),
        sa.Column('new_attempt_id',sa.Integer,sa.ForeignKey('edc_participation_attempts.id'),nullable=False),
        sa.Column('reason',sa.String(32),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.CheckConstraint("reason IN ('GROUP_CORRECTION','LOST_CAPABILITY','OPERATIVE_CORRECTION')",name='ck_edc_replacement_reason'))


def downgrade():
    # Never silently drop access history in a populated instance.
    connection=op.get_bind()
    if connection.execute(sa.text('SELECT count(*) FROM edc_participations')).scalar():
        raise RuntimeError('Hay historial de participaciones; recuperar respaldo en otro destino, no borrar historial.')
    for name in ('edc_participation_audits','edc_participation_attempts','edc_participations','edc_entry_groups','edc_entry_campaigns'):
        op.drop_table(name)
