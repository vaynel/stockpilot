"""observe-only daytrade variants get their own table, apart from daytrade_events

Creates one new table with no foreign key, so no existing table is locked or rewritten.
Apply outside market hours. downgrade() drops the table and every observation in it.

Revision ID: a9d3c5e7f214
Revises: d7a4e2b9c150
Create Date: 2026-12-19 13:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a9d3c5e7f214'
down_revision: Union[str, Sequence[str], None] = 'd7a4e2b9c150'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # A new empty table without foreign keys: no lock on daytrade_configs or daytrade_events.
    # If something still holds a conflicting lock, fail fast instead of queueing live writes behind us.
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.create_table(
        "daytrade_observations",
        sa.Column("observation_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("config_id", sa.BigInteger(), nullable=False),
        sa.Column("assignment_id", sa.BigInteger(), nullable=True),
        sa.Column("version_id", sa.BigInteger(), nullable=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("variant", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False, server_default=""),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("signal_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gap_pct", sa.Numeric(), nullable=True),
        sa.Column("open_krw", sa.Numeric(), nullable=True),
        sa.Column("hold_low_krw", sa.Numeric(), nullable=True),
        sa.Column("hold_close_krw", sa.Numeric(), nullable=True),
        sa.Column("trigger_price_krw", sa.Numeric(), nullable=True),
        sa.Column("quoted_price_krw", sa.Numeric(), nullable=True),
        sa.Column("fill_price_krw", sa.Numeric(), nullable=True),
        sa.Column("slippage_bps", sa.Numeric(), nullable=True),
        sa.Column("qty", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stop_pct", sa.Numeric(), nullable=True),
        sa.Column("pnl_krw", sa.Numeric(), nullable=True),
        sa.Column("return_pct", sa.Numeric(), nullable=True),
        sa.Column("restored", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("mode IN ('shadow', 'live')", name="ck_daytrade_observations_mode"),
        sa.CheckConstraint("event_type IN ('entry', 'exit', 'skip')", name="ck_daytrade_observations_type"),
        sa.CheckConstraint("length(variant) BETWEEN 1 AND 40", name="ck_daytrade_observations_variant"),
    )
    op.create_index("ix_daytrade_observations_config_id", "daytrade_observations", ["config_id"])
    op.create_index("ix_daytrade_observations_day_variant", "daytrade_observations", ["trade_date", "variant", "observation_id"])


def downgrade() -> None:
    op.drop_index("ix_daytrade_observations_day_variant", table_name="daytrade_observations")
    op.drop_index("ix_daytrade_observations_config_id", table_name="daytrade_observations")
    op.drop_table("daytrade_observations")
