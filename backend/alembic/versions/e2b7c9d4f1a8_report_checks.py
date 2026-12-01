"""report checks: the conditions a stock report leaves to be judged later

Revision ID: e2b7c9d4f1a8
Revises: d9f4a6c13e27
Create Date: 2026-12-02 02:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e2b7c9d4f1a8'
down_revision: Union[str, Sequence[str], None] = 'd9f4a6c13e27'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('report_checks',
    sa.Column('check_id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('report_id', sa.BigInteger(), nullable=False),
    sa.Column('key', sa.Text(), nullable=False),
    sa.Column('symbol', sa.Text(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('threshold_krw', sa.Numeric(), nullable=True),
    sa.Column('ma_days', sa.Integer(), nullable=True),
    sa.Column('index_name', sa.Text(), nullable=True),
    sa.Column('horizon_days', sa.Integer(), nullable=False),
    sa.Column('made_on', sa.Date(), nullable=False),
    sa.Column('base_close_krw', sa.Numeric(), nullable=False),
    sa.Column('base_index', sa.Numeric(), nullable=True),
    sa.Column('due_on', sa.Date(), nullable=False),
    sa.Column('label', sa.Text(), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('status', sa.Text(), server_default='pending', nullable=False),
    sa.Column('judged_on', sa.Date(), nullable=True),
    sa.Column('judged_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('observed_close_krw', sa.Numeric(), nullable=True),
    sa.Column('observed_value', sa.Numeric(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('close_above', 'above_ma', 'beats_index')", name='ck_report_checks_kind'),
    sa.CheckConstraint("status IN ('pending', 'met', 'missed', 'void')", name='ck_report_checks_status'),
    sa.CheckConstraint('horizon_days > 0', name='ck_report_checks_horizon'),
    sa.ForeignKeyConstraint(['report_id'], ['reports.report_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('check_id'),
    sa.UniqueConstraint('report_id', 'key')
    )
    op.create_index('ix_report_checks_pending_due', 'report_checks', ['due_on'], unique=False, postgresql_where=sa.text("status = 'pending'"))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_report_checks_pending_due', table_name='report_checks', postgresql_where=sa.text("status = 'pending'"))
    op.drop_table('report_checks')
