"""user factors: formulas an investor registered with a period and a name

Revision ID: f2b8c4d6e013
Revises: e1a7b3c5d902
Create Date: 2026-12-02 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f2b8c4d6e013'
down_revision: Union[str, Sequence[str], None] = 'e1a7b3c5d902'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('user_factors',
    sa.Column('factor_id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('formula', sa.Text(), nullable=False),
    sa.Column('period', sa.Integer(), nullable=False),
    sa.Column('definition_version', sa.Integer(), server_default='1', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('period BETWEEN 2 AND 120', name='ck_user_factors_period'),
    sa.ForeignKeyConstraint(['user_id'], ['users.user_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('factor_id'),
    sa.UniqueConstraint('user_id', 'name', name='uq_user_factors_user_name'),
    sa.UniqueConstraint('user_id', 'formula', 'period', name='uq_user_factors_user_formula_period')
    )


def downgrade() -> None:
    """Downgrade schema. Strategies built with a registered factor keep working: the key says what it computes."""
    op.drop_table('user_factors')
