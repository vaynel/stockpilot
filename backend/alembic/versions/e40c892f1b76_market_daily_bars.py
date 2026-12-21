"""Keep broker daily bars separate from the minute-derived bars.

Downgrade discards the research history.
"""
import sqlalchemy as sa
from alembic import op

revision = "e40c892f1b76"
down_revision = "c7d2e9f4a1b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.create_table(
        "market_daily_bars",
        sa.Column("symbol", sa.Text(), primary_key=True),
        sa.Column("trade_date", sa.Date(), primary_key=True),
        sa.Column("open_krw", sa.Numeric(), nullable=False),
        sa.Column("high_krw", sa.Numeric(), nullable=False),
        sa.Column("low_krw", sa.Numeric(), nullable=False),
        sa.Column("close_krw", sa.Numeric(), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False),
        sa.Column("turnover_krw", sa.Numeric(), nullable=False),
        sa.Column("adjusted", sa.Boolean(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_market_daily_bars_trade_date", "market_daily_bars", ["trade_date"])


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.drop_table("market_daily_bars")
