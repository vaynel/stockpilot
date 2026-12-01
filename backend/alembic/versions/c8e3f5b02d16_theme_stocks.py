"""theme stocks

Revision ID: c8e3f5b02d16
Revises: b7d2e4a91c05
Create Date: 2026-12-01 23:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c8e3f5b02d16'
down_revision: Union[str, Sequence[str], None] = 'b7d2e4a91c05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('theme_stocks',
    sa.Column('theme_code', sa.Text(), nullable=False),
    sa.Column('symbol', sa.Text(), nullable=False),
    sa.Column('theme_name', sa.Text(), nullable=False),
    sa.Column('name', sa.Text(), server_default='', nullable=False),
    sa.Column('seen_on', sa.Date(), nullable=False),
    sa.PrimaryKeyConstraint('theme_code', 'symbol')
    )
    op.create_index('ix_theme_stocks_symbol', 'theme_stocks', ['symbol'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_theme_stocks_symbol', table_name='theme_stocks')
    op.drop_table('theme_stocks')
