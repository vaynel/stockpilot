"""what was traded in each stock in the first half hour of a day, for the leading themes

Revision ID: b5e1d9c3a742
Revises: d7a4e1c9b205
Create Date: 2026-12-09 08:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b5e1d9c3a742'
down_revision: Union[str, Sequence[str], None] = 'd7a4e1c9b205'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('open_turnovers',
    sa.Column('trade_date', sa.Date(), nullable=False),
    sa.Column('symbol', sa.Text(), nullable=False),
    sa.Column('turnover_krw', sa.Numeric(), nullable=False),
    sa.Column('change_pct', sa.Numeric(), nullable=True),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('read_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('trade_date', 'symbol')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('open_turnovers')
