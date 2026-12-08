"""add daytrade realtime tables

Revision ID: d7a4e1c9b205
Revises: c4e9f2a1d803
Create Date: 2026-12-09 00:32:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d7a4e1c9b205"
down_revision: Union[str, Sequence[str], None] = "c4e9f2a1d803"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "daytrade_configs",
        sa.Column("config_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("mode", sa.Text(), server_default="shadow", nullable=False),
        sa.Column("account_id", sa.BigInteger(), sa.ForeignKey("accounts.account_id", ondelete="SET NULL"), nullable=True),
        sa.Column("version_id", sa.BigInteger(), sa.ForeignKey("strategy_versions.version_id", ondelete="SET NULL"), nullable=True),
        sa.Column("watch_group_id", sa.BigInteger(), sa.ForeignKey("watch_groups.group_id", ondelete="SET NULL"), nullable=True),
        sa.Column("budget_krw", sa.Numeric(), server_default="1000000", nullable=False),
        sa.Column("max_positions", sa.Integer(), server_default="3", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("mode IN ('shadow', 'live')", name="ck_daytrade_configs_mode"),
        sa.CheckConstraint("budget_krw > 0", name="ck_daytrade_configs_budget"),
        sa.CheckConstraint("max_positions BETWEEN 1 AND 10", name="ck_daytrade_configs_positions"),
    )
    op.create_index("ix_daytrade_configs_account_id", "daytrade_configs", ["account_id"])
    op.create_index("ix_daytrade_configs_version_id", "daytrade_configs", ["version_id"])
    op.create_index("ix_daytrade_configs_watch_group_id", "daytrade_configs", ["watch_group_id"])

    op.create_table(
        "daytrade_sessions",
        sa.Column("config_id", sa.BigInteger(), sa.ForeignKey("daytrade_configs.config_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("status", sa.Text(), server_default="idle", nullable=False),
        sa.Column("ws_connected", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("subscribed_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("tick_count", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("last_tick_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("active_mode", sa.Text(), server_default="shadow", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("watchlist_state", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.CheckConstraint("status IN ('idle', 'connecting', 'connected', 'reconnecting', 'error', 'stopped')", name="ck_daytrade_sessions_status"),
        sa.CheckConstraint("active_mode IN ('shadow', 'live')", name="ck_daytrade_sessions_mode"),
    )

    op.create_table(
        "daytrade_events",
        sa.Column("event_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("config_id", sa.BigInteger(), sa.ForeignKey("daytrade_configs.config_id", ondelete="CASCADE"), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), server_default="", nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("trigger_price_krw", sa.Numeric(), nullable=True),
        sa.Column("quoted_price_krw", sa.Numeric(), nullable=True),
        sa.Column("fill_price_krw", sa.Numeric(), nullable=True),
        sa.Column("slippage_bps", sa.Numeric(), nullable=True),
        sa.Column("qty", sa.Integer(), server_default="0", nullable=False),
        sa.Column("pnl_krw", sa.Numeric(), nullable=True),
        sa.Column("return_pct", sa.Numeric(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("mode IN ('shadow', 'live')", name="ck_daytrade_events_mode"),
        sa.CheckConstraint("event_type IN ('signal', 'entry', 'exit', 'skip', 'error')", name="ck_daytrade_events_type"),
    )
    op.create_index("ix_daytrade_events_config_id", "daytrade_events", ["config_id"])
    op.create_index("ix_daytrade_events_config_day_id", "daytrade_events", ["config_id", "trade_date", "event_id"])


def downgrade() -> None:
    op.drop_index("ix_daytrade_events_config_day_id", table_name="daytrade_events")
    op.drop_index("ix_daytrade_events_config_id", table_name="daytrade_events")
    op.drop_table("daytrade_events")
    op.drop_table("daytrade_sessions")
    op.drop_index("ix_daytrade_configs_watch_group_id", table_name="daytrade_configs")
    op.drop_index("ix_daytrade_configs_version_id", table_name="daytrade_configs")
    op.drop_index("ix_daytrade_configs_account_id", table_name="daytrade_configs")
    op.drop_table("daytrade_configs")
