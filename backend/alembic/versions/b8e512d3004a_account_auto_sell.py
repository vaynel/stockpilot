"""Allow each account to pause automatic sell orders."""
from alembic import op
import sqlalchemy as sa

revision = "b8e512d3004a"
down_revision = "a8d4e9c1b207"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("auto_sell_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("accounts", "auto_sell_enabled")
