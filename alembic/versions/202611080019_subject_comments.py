"""Opt-in subject comments; existing captures and grades are not rewritten."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '202611080019'
down_revision = '202611020018'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('edc_subject_comment_campaigns',
        sa.Column('campaign_id', sa.Integer, sa.ForeignKey('evaluation_campaigns.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('enabled', sa.Boolean, nullable=False, server_default=sa.text('false')),
        sa.Column('form_contract', sa.String(40), nullable=False),
        sa.Column('notice_version', sa.String(60), nullable=False),
        sa.Column('notice_sha256', sa.String(64), nullable=False))
    op.create_table('edc_subject_comment_sessions',
        sa.Column('session_id', sa.Integer, sa.ForeignKey('evaluation_sessions.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('enabled', sa.Boolean, nullable=False),
        sa.Column('form_contract', sa.String(40), nullable=False),
        sa.Column('notice_version', sa.String(60), nullable=False),
        sa.Column('notice_sha256', sa.String(64), nullable=False),
        sa.Column('notice_text', sa.Text, nullable=False),
        sa.CheckConstraint('char_length(notice_text) <= 4000', name='ck_subject_notice_length'))
    op.create_table('edc_subject_comments',
        sa.Column('response_id', sa.Integer, sa.ForeignKey('evaluation_responses.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('context_snapshot', postgresql.JSONB, nullable=False),
        sa.Column('comment', sa.Text),
        sa.Column('revision', sa.Integer, nullable=False, server_default=sa.text('0')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('comment IS NULL OR char_length(comment) <= 500', name='ck_subject_comment_length'),
        sa.CheckConstraint('revision >= 0', name='ck_subject_comment_revision'),
        sa.CheckConstraint("jsonb_typeof(context_snapshot) = 'object'", name='ck_subject_context_object'))
    op.execute("""CREATE FUNCTION edc_guard_subject_context() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Subject comment context is retained'; END IF;
      IF TG_TABLE_NAME='edc_subject_comment_sessions' THEN
        IF NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'Subject session context is immutable'; END IF;
      ELSIF NEW.response_id IS DISTINCT FROM OLD.response_id
         OR NEW.context_snapshot IS DISTINCT FROM OLD.context_snapshot
         OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Subject block context is immutable';
      END IF;
      RETURN NEW;
    END $$""")
    for table in ('edc_subject_comment_sessions', 'edc_subject_comments'):
        op.execute(f'CREATE TRIGGER {table}_guard BEFORE UPDATE OR DELETE ON {table} '
                   'FOR EACH ROW EXECUTE FUNCTION edc_guard_subject_context()')


def downgrade():
    raise RuntimeError('No destructive downgrade: use a compatible release retaining subject comments')
