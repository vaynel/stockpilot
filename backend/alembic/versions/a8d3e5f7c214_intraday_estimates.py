"""the exchange's running estimate of foreigners and institutions for one stock, read on the day

Revision ID: a8d3e5f7c214
Revises: f6a2c8e4d103
Create Date: 2026-12-08 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a8d3e5f7c214'
down_revision: Union[str, Sequence[str], None] = 'f6a2c8e4d103'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('intraday_estimates',
    sa.Column('trade_date', sa.Date(), nullable=False),
    sa.Column('symbol', sa.Text(), nullable=False),
    sa.Column('at', sa.Text(), nullable=False),
    sa.Column('foreign_qty', sa.BigInteger(), nullable=False),
    sa.Column('institution_qty', sa.BigInteger(), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('trade_date', 'symbol', 'at')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('intraday_estimates')
