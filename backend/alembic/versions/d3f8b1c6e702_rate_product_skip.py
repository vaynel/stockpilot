"""rate products as a reason a candidate gets no plan

Revision ID: d3f8b1c6e702
Revises: ae408b6d23f7
Create Date: 2026-12-03 22:10:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd3f8b1c6e702'
down_revision: Union[str, Sequence[str], None] = 'ae408b6d23f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BEFORE = ("restricted", "risk_disclosure", "not_eligible", "price_break", "no_history", "held", "over_limit", "not_near", "no_quote")
AFTER = ("restricted", "rate_product", *BEFORE[1:])


def _check(reasons) -> str:
    return "reason IN (" + ", ".join(f"'{r}'" for r in reasons) + ")"


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint('ck_trade_plan_skips_reason', 'trade_plan_skips', type_='check')
    op.create_check_constraint('ck_trade_plan_skips_reason', 'trade_plan_skips', _check(AFTER))


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM trade_plan_skips WHERE reason = 'rate_product'")
    op.drop_constraint('ck_trade_plan_skips_reason', 'trade_plan_skips', type_='check')
    op.create_check_constraint('ck_trade_plan_skips_reason', 'trade_plan_skips', _check(BEFORE))
