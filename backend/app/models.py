"""Tables of the first slice: users, sessions, broker accounts and their balance snapshots.

Column names follow 테이블 정의서.md. Columns that document does not have yet are marked "added".
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, LargeBinary, Numeric, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Id = BigInteger
Time = DateTime(timezone=True)


class User(Base):
    __tablename__ = "users"
    user_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    login_name: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())  # added


class LoginSession(Base):
    __tablename__ = "login_sessions"
    session_key_hash: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(Time)
    revoked_at: Mapped[datetime | None] = mapped_column(Time)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())  # added


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("user_id", "broker", "broker_account_key"),)
    account_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    broker: Mapped[str] = mapped_column(Text)  # kiwoom | kis
    # added: real | paper. The two use different broker hosts.
    environment: Mapped[str] = mapped_column(Text)
    # Keyed hash of the account number, so the same account cannot be added twice without storing the number in clear.
    broker_account_key: Mapped[str] = mapped_column(Text)
    account_number_masked: Mapped[str] = mapped_column(Text)  # added: last four digits for the screen
    account_alias: Mapped[str] = mapped_column(Text)
    connection_status: Mapped[str] = mapped_column(Text)  # connected | disconnected | check_failed
    # added: outcome of the last balance sync, so the screen can tell "never", "ok" and "failed" apart.
    sync_status: Mapped[str] = mapped_column(Text, server_default="never")  # never | succeeded | failed
    sync_error: Mapped[str | None] = mapped_column(Text)
    last_sync_attempt_at: Mapped[datetime | None] = mapped_column(Time)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())

    credential: Mapped["AccountCredential | None"] = relationship(cascade="all, delete-orphan", uselist=False)


class AccountCredential(Base):
    __tablename__ = "account_credentials"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), primary_key=True)
    secret_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_ref: Mapped[str] = mapped_column(Text)
    masked_key: Mapped[str] = mapped_column(Text)  # added
    verified_at: Mapped[datetime] = mapped_column(Time)


class BrokerToken(Base):
    """added: brokers limit how often a token may be issued, so one token is reused until it expires."""

    __tablename__ = "broker_tokens"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), primary_key=True)
    token_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime] = mapped_column(Time)


class AccountSnapshot(Base):
    __tablename__ = "account_snapshots"
    __table_args__ = (UniqueConstraint("account_id", "as_of"),)
    snapshot_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"))
    as_of: Mapped[datetime] = mapped_column(Time)
    cash_krw: Mapped[Decimal] = mapped_column(Numeric)
    # NULL when the broker call used here does not report it. Never stored as 0.
    buying_power_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    equity_krw: Mapped[Decimal] = mapped_column(Numeric)

    positions: Mapped[list["PositionSnapshot"]] = relationship(cascade="all, delete-orphan", order_by="PositionSnapshot.symbol")


class PositionSnapshot(Base):
    __tablename__ = "position_snapshots"
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("account_snapshots.snapshot_id", ondelete="CASCADE"), primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)  # added
    position_qty: Mapped[int] = mapped_column(BigInteger)
    sellable_qty: Mapped[int] = mapped_column(BigInteger)
    avg_price_krw: Mapped[Decimal] = mapped_column(Numeric)  # added
    price_krw: Mapped[Decimal] = mapped_column(Numeric)  # added
    value_krw: Mapped[Decimal] = mapped_column(Numeric)  # added
    valuation_pnl_krw: Mapped[Decimal] = mapped_column(Numeric)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    audit_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    event_key: Mapped[str] = mapped_column(Text, unique=True)
    request_id: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.user_id"))
    actor_type: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[str | None] = mapped_column(Text)
    # No foreign key: the record must outlive a deleted account.
    account_id: Mapped[int | None] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text)
    reason_code: Mapped[str | None] = mapped_column(Text)
    changes: Mapped[dict | None] = mapped_column(JSONB)
