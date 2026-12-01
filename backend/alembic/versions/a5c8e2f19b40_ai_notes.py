"""ai notes

Revision ID: a5c8e2f19b40
Revises: e2b7c9d4f1a8
Create Date: 2026-12-02 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a5c8e2f19b40'
down_revision: Union[str, Sequence[str], None] = 'e2b7c9d4f1a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('ai_notes',
    sa.Column('note_id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('trade_date', sa.Date(), nullable=False),
    sa.Column('plan_id', sa.BigInteger(), nullable=True),
    sa.Column('lines', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('facts', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('warnings', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('ai_provider', sa.Text(), nullable=True),
    sa.Column('ai_model', sa.Text(), nullable=True),
    sa.Column('input_tokens', sa.Integer(), nullable=True),
    sa.Column('output_tokens', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('plan', 'trade_day', 'journal_questions')", name='ck_ai_notes_kind'),
    sa.CheckConstraint("(kind = 'plan') = (plan_id IS NOT NULL)", name='ck_ai_notes_plan'),
    sa.ForeignKeyConstraint(['plan_id'], ['trade_plans.plan_id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.user_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('note_id')
    )
    op.create_index(op.f('ix_ai_notes_user_id'), 'ai_notes', ['user_id'], unique=False)
    op.create_index('uq_ai_notes_plan', 'ai_notes', ['plan_id'], unique=True, postgresql_where=sa.text('plan_id IS NOT NULL'))
    op.create_index('uq_ai_notes_user_kind_day', 'ai_notes', ['user_id', 'kind', 'trade_date'], unique=True, postgresql_where=sa.text('plan_id IS NULL'))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_ai_notes_user_kind_day', table_name='ai_notes', postgresql_where=sa.text('plan_id IS NULL'))
    op.drop_index('uq_ai_notes_plan', table_name='ai_notes', postgresql_where=sa.text('plan_id IS NOT NULL'))
    op.drop_index(op.f('ix_ai_notes_user_id'), table_name='ai_notes')
    op.drop_table('ai_notes')
