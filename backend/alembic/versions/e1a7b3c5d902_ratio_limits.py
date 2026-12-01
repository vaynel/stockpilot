"""ratio limits: the largest order and the budget as a share of the account

Revision ID: e1a7b3c5d902
Revises: a5c8e2f19b40
Create Date: 2026-12-02 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e1a7b3c5d902'
down_revision: Union[str, Sequence[str], None] = 'a5c8e2f19b40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('account_ratio_limits',
    sa.Column('account_id', sa.BigInteger(), nullable=False),
    sa.Column('max_order_pct', sa.Numeric(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('max_order_pct > 0 AND max_order_pct <= 100', name='ck_account_ratio_limits_pct'),
    sa.ForeignKeyConstraint(['account_id'], ['accounts.account_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('account_id')
    )
    op.create_table('assignment_ratio_limits',
    sa.Column('assignment_id', sa.BigInteger(), nullable=False),
    sa.Column('budget_pct', sa.Numeric(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('budget_pct > 0 AND budget_pct <= 100', name='ck_assignment_ratio_limits_pct'),
    sa.ForeignKeyConstraint(['assignment_id'], ['strategy_assignments.assignment_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('assignment_id')
    )


def downgrade() -> None:
    """Downgrade schema. The fixed amounts were never changed, so they apply again."""
    op.drop_table('assignment_ratio_limits')
    op.drop_table('account_ratio_limits')
