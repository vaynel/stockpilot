"""order intents keep the price the decision saw

Revision ID: a94f20d6b318
Revises: e7a1c3b95d20
Create Date: 2026-12-01 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a94f20d6b318'
down_revision: Union[str, Sequence[str], None] = 'e7a1c3b95d20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('order_intents', sa.Column('expected_price_krw', sa.Numeric(), nullable=True))
    # Orders made before this column: the watcher wrote the price it saw into the plan's event in the same
    # transaction as the intent, so both rows carry the same time. An intent without such an event stays empty.
    op.execute("""
        UPDATE order_intents AS i
        SET expected_price_krw = (e.detail->>'price')::numeric
        FROM trade_plan_events AS e
        WHERE e.plan_id = i.plan_id AND e.at = i.created_at AND e.detail ? 'price'
          AND ((i.purpose = 'entry' AND e.kind = 'signal') OR (i.purpose = 'exit' AND e.kind = 'exit_signal'))
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('order_intents', 'expected_price_krw')
