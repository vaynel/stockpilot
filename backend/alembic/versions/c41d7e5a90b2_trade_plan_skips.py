"""trade plan skips

Revision ID: c41d7e5a90b2
Revises: 9029d902cbbf
Create Date: 2026-12-01 21:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c41d7e5a90b2'
down_revision: Union[str, Sequence[str], None] = '9029d902cbbf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('trade_plan_skips',
    sa.Column('skip_id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('account_id', sa.BigInteger(), nullable=False),
    sa.Column('assignment_id', sa.BigInteger(), nullable=True),
    sa.Column('version_id', sa.BigInteger(), nullable=False),
    sa.Column('trade_date', sa.Date(), nullable=False),
    sa.Column('symbol', sa.Text(), nullable=False),
    sa.Column('name', sa.Text(), nullable=True),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("reason IN ('restricted', 'not_eligible', 'price_break', 'no_history', 'held', 'over_limit', 'not_near', 'no_quote')", name='ck_trade_plan_skips_reason'),
    sa.ForeignKeyConstraint(['account_id'], ['accounts.account_id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['assignment_id'], ['strategy_assignments.assignment_id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['version_id'], ['strategy_versions.version_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('skip_id'),
    sa.UniqueConstraint('assignment_id', 'symbol', 'trade_date', name='uq_trade_plan_skips_assignment_symbol_day')
    )
    op.create_index('ix_trade_plan_skips_account_day', 'trade_plan_skips', ['account_id', 'trade_date'], unique=False)
    op.create_index(op.f('ix_trade_plan_skips_version_id'), 'trade_plan_skips', ['version_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_trade_plan_skips_version_id'), table_name='trade_plan_skips')
    op.drop_index('ix_trade_plan_skips_account_day', table_name='trade_plan_skips')
    op.drop_table('trade_plan_skips')
