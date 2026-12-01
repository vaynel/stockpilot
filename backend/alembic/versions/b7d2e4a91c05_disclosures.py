"""disclosures and DART company codes

Revision ID: b7d2e4a91c05
Revises: a94f20d6b318
Create Date: 2026-12-01 23:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b7d2e4a91c05'
down_revision: Union[str, Sequence[str], None] = 'a94f20d6b318'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('dart_corps',
    sa.Column('symbol', sa.Text(), nullable=False),
    sa.Column('corp_code', sa.Text(), nullable=False),
    sa.Column('corp_name', sa.Text(), nullable=False),
    sa.Column('listed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('symbol')
    )
    op.create_table('disclosures',
    sa.Column('rcept_no', sa.Text(), nullable=False),
    sa.Column('rcept_dt', sa.Date(), nullable=False),
    sa.Column('symbol', sa.Text(), nullable=False),
    sa.Column('corp_name', sa.Text(), nullable=False),
    sa.Column('report_nm', sa.Text(), nullable=False),
    sa.Column('filer_name', sa.Text(), server_default='', nullable=False),
    sa.Column('is_risk', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('risk_words', sa.Text(), nullable=True),
    sa.Column('collected_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('rcept_no')
    )
    op.create_index('ix_disclosures_symbol_date', 'disclosures', ['symbol', 'rcept_dt'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_disclosures_symbol_date', table_name='disclosures')
    op.drop_table('disclosures')
    op.drop_table('dart_corps')
