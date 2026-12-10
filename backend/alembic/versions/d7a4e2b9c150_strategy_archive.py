"""a strategy can be archived: when, why in one word, and the evidence

Revision ID: d7a4e2b9c150
Revises: c3f8a2d6e914
Create Date: 2026-12-10 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd7a4e2b9c150'
down_revision: Union[str, Sequence[str], None] = 'c3f8a2d6e914'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('strategies', sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('strategies', sa.Column('archive_category', sa.Text(), nullable=True))
    op.add_column('strategies', sa.Column('archive_reason', sa.Text(), nullable=True))
    op.create_check_constraint('ck_strategies_archive_set', 'strategies',
                               "(archived_at IS NULL) = (archive_category IS NULL) AND (archived_at IS NULL) = (archive_reason IS NULL)")
    op.create_check_constraint('ck_strategies_archive_category', 'strategies', "archive_category IN ('no_alpha', 'superseded', 'other')")
    op.create_check_constraint('ck_strategies_archive_reason', 'strategies', "length(archive_reason) BETWEEN 1 AND 2000")


def downgrade() -> None:
    op.drop_constraint('ck_strategies_archive_reason', 'strategies')
    op.drop_constraint('ck_strategies_archive_category', 'strategies')
    op.drop_constraint('ck_strategies_archive_set', 'strategies')
    op.drop_column('strategies', 'archive_reason')
    op.drop_column('strategies', 'archive_category')
    op.drop_column('strategies', 'archived_at')
