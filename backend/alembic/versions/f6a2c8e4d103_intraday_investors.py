"""one stock's net buying by kind of investor during a day, from Kiwoom's intraday chart

Revision ID: f6a2c8e4d103
Revises: d42ae61bc903
Create Date: 2026-12-08 21:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f6a2c8e4d103'
down_revision: Union[str, Sequence[str], None] = 'd42ae61bc903'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AMOUNTS = ('foreign_mkrw', 'institution_mkrw', 'trust_mkrw', 'insurance_mkrw', 'bank_mkrw', 'pension_mkrw', 'corporate_mkrw', 'state_mkrw')


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('intraday_investors',
    sa.Column('trade_date', sa.Date(), nullable=False),
    sa.Column('symbol', sa.Text(), nullable=False),
    sa.Column('at', sa.Text(), nullable=False),
    *[sa.Column(name, sa.BigInteger(), nullable=False) for name in AMOUNTS],
    sa.Column('read_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('trade_date', 'symbol', 'at')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('intraday_investors')
