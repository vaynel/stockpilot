"""exclude risk disclosures: the investor's switch and the skip reason

Revision ID: d9f4a6c13e27
Revises: c8e3f5b02d16
Create Date: 2026-12-02 00:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd9f4a6c13e27'
down_revision: Union[str, Sequence[str], None] = 'c8e3f5b02d16'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD = "reason IN ('restricted', 'not_eligible', 'price_break', 'no_history', 'held', 'over_limit', 'not_near', 'no_quote')"
NEW = "reason IN ('restricted', 'risk_disclosure', 'not_eligible', 'price_break', 'no_history', 'held', 'over_limit', 'not_near', 'no_quote')"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('user_settings', sa.Column('exclude_risk_disclosures', sa.Boolean(), server_default='false', nullable=False))
    op.drop_constraint('ck_trade_plan_skips_reason', 'trade_plan_skips', type_='check')
    op.create_check_constraint('ck_trade_plan_skips_reason', 'trade_plan_skips', NEW)


def downgrade() -> None:
    """Downgrade schema. Rows with the new reason go: the old constraint would refuse them."""
    op.execute("DELETE FROM trade_plan_skips WHERE reason = 'risk_disclosure'")
    op.drop_constraint('ck_trade_plan_skips_reason', 'trade_plan_skips', type_='check')
    op.create_check_constraint('ck_trade_plan_skips_reason', 'trade_plan_skips', OLD)
    op.drop_column('user_settings', 'exclude_risk_disclosures')
