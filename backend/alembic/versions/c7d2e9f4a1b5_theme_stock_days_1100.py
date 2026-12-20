"""theme readings at 11:00: let theme_stock_days keep the 1100 slot

theme_days has no check on its slot. theme_stock_days allowed only 0930 and close.
The table is a few days old and small, so swapping the check is quick. Apply outside market hours, before the
collector runs the new code: a 1100 reading made under the old check stores theme_days but loses its members.
downgrade() deletes the 1100 member lists for good. Upgrading again does not bring them back.

Revision ID: c7d2e9f4a1b5
Revises: b4e8f1a2c6d3
Create Date: 2026-12-20 19:30:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = 'c7d2e9f4a1b5'
down_revision: Union[str, Sequence[str], None] = 'b4e8f1a2c6d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.drop_constraint("ck_theme_stock_days_slot", "theme_stock_days", type_="check")
    op.create_check_constraint("ck_theme_stock_days_slot", "theme_stock_days", "slot IN ('0930', '1100', 'close')")


def downgrade() -> None:
    # The 1100 rows would break the old check: they go first.
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.execute("DELETE FROM theme_stock_days WHERE slot = '1100'")
    op.drop_constraint("ck_theme_stock_days_slot", "theme_stock_days", type_="check")
    op.create_check_constraint("ck_theme_stock_days_slot", "theme_stock_days", "slot IN ('0930', 'close')")
