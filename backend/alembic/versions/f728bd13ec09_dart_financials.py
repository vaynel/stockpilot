"""DART research history, checkpoints and daily call counts.

Downgrade discards the research history and its collection state.
"""
import sqlalchemy as sa
from alembic import op

revision = "f728bd13ec09"
down_revision = "e40c892f1b76"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.create_table(
        "dart_financials",
        sa.Column("corp_code", sa.Text(), primary_key=True),
        sa.Column("bsns_year", sa.Integer(), primary_key=True),
        sa.Column("reprt_code", sa.Text(), primary_key=True),
        sa.Column("rcept_no", sa.Text(), primary_key=True),
        sa.Column("fs_div", sa.Text(), primary_key=True),
        sa.Column("account", sa.Text(), primary_key=True),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("rcept_dt", sa.Date(), nullable=False),
        sa.Column("account_nm", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text()),
        sa.Column("thstrm_dt", sa.Text()),
        sa.Column("amount", sa.Numeric()),
        sa.Column("ytd_amount", sa.Numeric()),
        sa.Column("collected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("fs_div IN ('CFS', 'OFS')", name="ck_dart_financials_fs"),
    )
    op.create_index("ix_dart_financials_symbol_date", "dart_financials", ["symbol", "rcept_dt"])
    op.create_table(
        "dart_shares",
        sa.Column("corp_code", sa.Text(), primary_key=True),
        sa.Column("bsns_year", sa.Integer(), primary_key=True),
        sa.Column("reprt_code", sa.Text(), primary_key=True),
        sa.Column("rcept_no", sa.Text(), primary_key=True),
        sa.Column("share_class", sa.Text(), primary_key=True),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("rcept_dt", sa.Date(), nullable=False),
        sa.Column("stlm_dt", sa.Date()),
        sa.Column("issued", sa.BigInteger()),
        sa.Column("treasury", sa.BigInteger()),
        sa.Column("circulating", sa.BigInteger()),
        sa.Column("collected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("reprt_code = '11011'", name="ck_dart_shares_annual"),
    )
    op.create_index("ix_dart_shares_symbol_date", "dart_shares", ["symbol", "rcept_dt"])
    op.create_table(
        "dart_financial_checks",
        sa.Column("kind", sa.Text(), primary_key=True),
        sa.Column("reprt_code", sa.Text(), primary_key=True),
        sa.Column("bsns_year", sa.Integer(), primary_key=True),
        sa.Column("corp_code", sa.Text(), primary_key=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("checked_on", sa.Date(), nullable=False),
        sa.CheckConstraint("kind IN ('accounts', 'shares')", name="ck_dart_financial_checks_kind"),
        sa.CheckConstraint("status IN ('saved', '013', 'missing', 'skipped')", name="ck_dart_financial_checks_status"),
    )
    op.create_table(
        "dart_financial_days",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("blocked", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.drop_table("dart_financial_days")
    op.drop_table("dart_financial_checks")
    op.drop_table("dart_shares")
    op.drop_table("dart_financials")
