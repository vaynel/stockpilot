"""Add etc_corp_mkrw to investor_daily for corporate buyback and affiliate net-buy tracking.

Revision ID: c4e9f2a1d803
Revises: a8d3e5f7c214
Create Date: 2026-12-08 23:37:00
"""
from alembic import op
import sqlalchemy as sa

revision = "c4e9f2a1d803"
down_revision = "a8d3e5f7c214"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("investor_daily", sa.Column("etc_corp_mkrw", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("investor_daily", "etc_corp_mkrw")
