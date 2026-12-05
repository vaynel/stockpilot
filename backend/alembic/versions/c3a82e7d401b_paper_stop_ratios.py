"""Keep the effective time of each paper sale percentage."""
from alembic import op
import sqlalchemy as sa

revision = "c3a82e7d401b"
down_revision = "b8e512d3004a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "paper_stop_ratios",
        sa.Column("account_id", sa.BigInteger(), sa.ForeignKey("accounts.account_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("symbol", sa.Text(), primary_key=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("sell_pct", sa.Integer(), nullable=False),
        sa.CheckConstraint("sell_pct BETWEEN 1 AND 100", name="paper_stop_ratio_range"),
    )


def downgrade():
    op.drop_table("paper_stop_ratios")
