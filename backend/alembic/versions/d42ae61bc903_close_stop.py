"""Opt-in close-based stop on a holding plan."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "d42ae61bc903"
down_revision = "c3a82e7d401b"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("trade_plans", sa.Column("close_stop", JSONB(), nullable=True))


def downgrade():
    op.drop_column("trade_plans", "close_stop")
