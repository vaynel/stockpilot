"""Add stepped profit_guard configuration to trade_plans."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a8d4e9c1b207"
down_revision = "c6f200d704ab"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("trade_plans", sa.Column("profit_guard", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("trade_plans", "profit_guard")
