"""Explicit instrument contract; existing instruments remain generic."""
from alembic import op
import sqlalchemy as sa

revision = "202610210014"
down_revision = "202610130013"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("evaluation_instruments", sa.Column("contract_code", sa.String(32),
        nullable=False, server_default="GENERIC_V1"))
    op.create_check_constraint("ck_evaluation_instrument_contract", "evaluation_instruments",
        "contract_code IN ('GENERIC_V1', 'EDC_NATIVE_1_10_V1')")


def downgrade():
    # Serialize the guard and DDL with concurrent instrument writers.
    op.execute("LOCK TABLE evaluation_instruments IN ACCESS EXCLUSIVE MODE")
    exists = op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM evaluation_instruments WHERE contract_code <> 'GENERIC_V1')"))
    if exists:
        raise RuntimeError("Downgrade bloqueado: existen instrumentos con contrato especial. Conservar el esquema y usar código compatible.")
    op.drop_constraint("ck_evaluation_instrument_contract", "evaluation_instruments", type_="check")
    op.drop_column("evaluation_instruments", "contract_code")
