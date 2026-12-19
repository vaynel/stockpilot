"""keep which stocks each theme held at every reading of a day

theme_stocks keeps only the newest list. Research on a past day needs the members as they were that day.
Creates one new table with no foreign key, so no existing table is locked or rewritten.
downgrade() drops the table and every kept list in it.

Revision ID: b4e8f1a2c6d3
Revises: a9d3c5e7f214
Create Date: 2026-12-20 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b4e8f1a2c6d3'
down_revision: Union[str, Sequence[str], None] = 'a9d3c5e7f214'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.create_table(
        "theme_stock_days",
        sa.Column("trade_date", sa.Date(), primary_key=True),
        sa.Column("slot", sa.Text(), primary_key=True),
        sa.Column("theme_code", sa.Text(), primary_key=True),
        sa.Column("symbol", sa.Text(), primary_key=True),
        sa.CheckConstraint("slot IN ('0930', 'close')", name="ck_theme_stock_days_slot"),
    )
    op.create_index("ix_theme_stock_days_symbol", "theme_stock_days", ["symbol", "trade_date"])


def downgrade() -> None:
    # Dropping the table drops its index too. Fail fast rather than wait behind a long research query.
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.drop_table("theme_stock_days")
