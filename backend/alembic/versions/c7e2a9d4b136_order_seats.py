"""seats that stop a second live order, and the last minute a plan was watched

Revision ID: c7e2a9d4b136
Revises: b4d1e6f8a235
Create Date: 2026-12-02 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c7e2a9d4b136'
down_revision: Union[str, Sequence[str], None] = 'b4d1e6f8a235'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LIVE = "status IN ('created', 'held', 'sending', 'unknown', 'accepted')"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('trade_plans', sa.Column('watched_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('order_intents', sa.Column('absent_count', sa.Integer(), server_default='0', nullable=False))
    op.create_index('uq_order_intents_plan_seat', 'order_intents', ['plan_id', 'purpose'], unique=True, postgresql_where=sa.text(LIVE))
    op.create_index('uq_order_intents_entry_seat', 'order_intents', ['account_id', 'symbol'], unique=True, postgresql_where=sa.text(f"purpose = 'entry' AND {LIVE}"))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_order_intents_entry_seat', table_name='order_intents')
    op.drop_index('uq_order_intents_plan_seat', table_name='order_intents')
    op.drop_column('order_intents', 'absent_count')
    op.drop_column('trade_plans', 'watched_at')
