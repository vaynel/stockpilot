"""Keep the leading stock with its theme snapshot."""
from alembic import op
import sqlalchemy as sa

revision = "c6f200d704ab"
down_revision = "d3f8b1c6e702"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("theme_days", sa.Column("leader_symbol", sa.Text(), nullable=True))
    op.add_column("theme_days", sa.Column("leader_name", sa.Text(), nullable=True))
    op.add_column("theme_days", sa.Column("leader_turnover_krw", sa.Numeric(), nullable=True))
    op.add_column("theme_days", sa.Column("leader_change_pct", sa.Numeric(), nullable=True))


def downgrade() -> None:
    op.drop_column("theme_days", "leader_change_pct")
    op.drop_column("theme_days", "leader_turnover_krw")
    op.drop_column("theme_days", "leader_name")
    op.drop_column("theme_days", "leader_symbol")
