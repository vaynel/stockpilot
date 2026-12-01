"""combo trials: rule combinations backtested over a chosen period and a checking period

Revision ID: a3c9d5e7f124
Revises: f2b8c4d6e013
Create Date: 2026-12-02 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a3c9d5e7f124'
down_revision: Union[str, Sequence[str], None] = 'f2b8c4d6e013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('combo_trials',
    sa.Column('trial_id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('status', sa.Text(), server_default='queued', nullable=False),
    sa.Column('request', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('results', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('progress_pct', sa.Integer(), server_default='0', nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed')", name='ck_combo_trials_status'),
    sa.ForeignKeyConstraint(['user_id'], ['users.user_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('trial_id')
    )
    op.create_index(op.f('ix_combo_trials_user_id'), 'combo_trials', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema. Strategies registered from a trial stay: they are rows of strategies."""
    op.drop_index(op.f('ix_combo_trials_user_id'), table_name='combo_trials')
    op.drop_table('combo_trials')
