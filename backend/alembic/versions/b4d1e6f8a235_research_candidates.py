"""research candidates and their validation tables

Revision ID: b4d1e6f8a235
Revises: a3c9d5e7f124
Create Date: 2026-12-02 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b4d1e6f8a235'
down_revision: Union[str, Sequence[str], None] = 'a3c9d5e7f124'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('research_candidates',
    sa.Column('candidate_id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('revision', sa.Text(), nullable=True),
    sa.Column('original_rule', sa.Text(), nullable=False),
    sa.Column('local_changes', sa.Text(), nullable=True),
    sa.Column('hypothesis', sa.Text(), nullable=True),
    sa.Column('status', sa.Text(), server_default='open', nullable=False),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('open', 'adopted', 'rejected')", name='ck_research_candidates_status'),
    sa.ForeignKeyConstraint(['user_id'], ['users.user_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('candidate_id'),
    sa.UniqueConstraint('user_id', 'name', name='uq_research_candidates_user_name')
    )
    op.create_table('candidate_validations',
    sa.Column('validation_id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('candidate_id', sa.BigInteger(), nullable=False),
    sa.Column('run_id', sa.BigInteger(), nullable=True),
    sa.Column('compare_run_id', sa.BigInteger(), nullable=True),
    sa.Column('counter_example', sa.Text(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['candidate_id'], ['research_candidates.candidate_id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['compare_run_id'], ['backtest_runs.run_id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['run_id'], ['backtest_runs.run_id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('validation_id')
    )
    op.create_index(op.f('ix_candidate_validations_candidate_id'), 'candidate_validations', ['candidate_id'], unique=False)
    op.create_index(op.f('ix_candidate_validations_run_id'), 'candidate_validations', ['run_id'], unique=False)
    op.create_index(op.f('ix_candidate_validations_compare_run_id'), 'candidate_validations', ['compare_run_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_candidate_validations_compare_run_id'), table_name='candidate_validations')
    op.drop_index(op.f('ix_candidate_validations_run_id'), table_name='candidate_validations')
    op.drop_index(op.f('ix_candidate_validations_candidate_id'), table_name='candidate_validations')
    op.drop_table('candidate_validations')
    op.drop_table('research_candidates')
