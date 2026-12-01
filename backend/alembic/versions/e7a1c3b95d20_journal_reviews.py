"""journal reviews

Revision ID: e7a1c3b95d20
Revises: c41d7e5a90b2
Create Date: 2026-12-01 22:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e7a1c3b95d20'
down_revision: Union[str, Sequence[str], None] = 'c41d7e5a90b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('journal_reviews',
    sa.Column('review_id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('journal_id', sa.BigInteger(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('length(text) BETWEEN 1 AND 5000', name='ck_journal_reviews_text'),
    sa.ForeignKeyConstraint(['journal_id'], ['journal_days.journal_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('review_id')
    )
    op.create_index(op.f('ix_journal_reviews_journal_id'), 'journal_reviews', ['journal_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_journal_reviews_journal_id'), table_name='journal_reviews')
    op.drop_table('journal_reviews')
