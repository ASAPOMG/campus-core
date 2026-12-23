"""Default new accounts to no access, preserving every existing user."""
from alembic import op
import sqlalchemy as sa

revision = "202610130013"
down_revision = "202609170012"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("users", "role", existing_type=sa.String(40), server_default="sin_acceso", existing_nullable=False)


def downgrade():
    op.alter_column("users", "role", existing_type=sa.String(40), server_default="admin", existing_nullable=False)
