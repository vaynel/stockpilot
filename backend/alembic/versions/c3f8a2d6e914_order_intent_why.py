"""why an automatic order was made, in words, kept on the intent

Revision ID: c3f8a2d6e914
Revises: b5e1d9c3a742
Create Date: 2026-12-10 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3f8a2d6e914'
down_revision: Union[str, Sequence[str], None] = 'b5e1d9c3a742'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('order_intents', sa.Column('why', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('order_intents', 'why')
