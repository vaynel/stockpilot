"""Tables of the first slice: users, sessions, broker accounts and their balance snapshots.

데이터 설계서.md is generated from these models by scripts/docgen/data.py. Columns marked "added" were not in the first design.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, Date, DateTime, ForeignKey, Identity, Index, LargeBinary, Numeric, Text, UniqueConstraint, func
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
    # owner: an investor with accounts of their own. viewer: sees one owner's screens and can change nothing.
    role: Mapped[str] = mapped_column(Text, server_default="owner")
    # The owner whose data a viewer sees. None for an owner.
    views_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.user_id"))


class UserSetting(Base):
    """What one investor chose for the whole service: the weekly goal and the numbers a backtest has to show."""

    __tablename__ = "user_settings"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)
    # The return the investor wants from a week, in percent. None: no goal.
    weekly_goal_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    # {"min_trades": ..., "min_return_pct": ..., "min_profit_factor": ..., "max_drawdown_pct": ...}. None: the defaults of the code.
    criteria: Mapped[dict | None] = mapped_column(JSONB)
    # The language model reports and decisions use: the service (anthropic, openai, google) and its model. None: not chosen.
    ai_provider: Mapped[str | None] = mapped_column(Text)
    ai_model: Mapped[str | None] = mapped_column(Text)
    # When on, the planner makes no trade plan for a stock with a risk disclosure in the last 30 days. Off unless the investor turns it on.
    exclude_risk_disclosures: Mapped[bool] = mapped_column(server_default="false")
    updated_at: Mapped[datetime] = mapped_column(Time, server_default=func.now(), onupdate=func.now())


class ServiceKey(Base):
    """A key of an outside service that is not a broker, such as DART. Stored encrypted and shown only by its last characters."""

    __tablename__ = "service_keys"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)
    provider: Mapped[str] = mapped_column(Text, primary_key=True)  # dart
    secret_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_hint: Mapped[str] = mapped_column(Text)
    # When the service last accepted the key.
    verified_at: Mapped[datetime] = mapped_column(Time)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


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
    # Existing holding plans could exit even without an account buy setting.
    auto_sell_enabled: Mapped[bool] = mapped_column(server_default="true")
    # added: outcome of the last balance sync, so the screen can tell "never", "ok" and "failed" apart.
    sync_status: Mapped[str] = mapped_column(Text, server_default="never")  # never | succeeded | failed
    sync_error: Mapped[str | None] = mapped_column(Text)
    last_sync_attempt_at: Mapped[datetime | None] = mapped_column(Time)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())

    credential: Mapped["AccountCredential | None"] = relationship(cascade="all, delete-orphan", uselist=False)


class PaperStopRatio(Base):
    __tablename__ = "paper_stop_ratios"
    __table_args__ = (CheckConstraint("sell_pct BETWEEN 1 AND 100", name="paper_stop_ratio_range"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    effective_at: Mapped[datetime] = mapped_column(Time, primary_key=True)
    sell_pct: Mapped[int]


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


class Stock(Base):
    """Listed securities, for names and search."""

    __tablename__ = "stocks"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    market: Mapped[str | None] = mapped_column(Text)
    is_trading: Mapped[bool] = mapped_column(server_default="true")
    # Trading state from the broker's stock list. is_trading is true only while trading_status is normal.
    trading_status: Mapped[str] = mapped_column(Text, server_default="normal")  # normal | halted | delisted
    is_managed: Mapped[bool] = mapped_column(server_default="false")  # 관리종목
    # The exchange's warning in its own words, such as 투자경고 or 정리매매. None when there is none.
    caution: Mapped[str | None] = mapped_column(Text)
    # When the stock was last seen in the broker's list. None: never checked, so the state is not known.
    status_checked_at: Mapped[datetime | None] = mapped_column(Time)
    updated_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class Order(Base):
    """One order at the broker, whoever placed it."""

    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("account_id", "broker_order_date", "broker_order_no"),)
    order_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    side: Mapped[str] = mapped_column(Text)  # buy | sell
    # Who placed it: auto (a program), personal (the investor, in the broker's app), unknown.
    source: Mapped[str] = mapped_column(Text)
    # Which system recorded it first: myfin (imported history), broker (found in broker history), stockpilot.
    origin: Mapped[str] = mapped_column(Text)
    # The broker's own words for how the order came in or what kind it was, such as 영웅문S# or 지정가.
    channel: Mapped[str | None] = mapped_column(Text)
    # sent | acceptance_pending | accepted | rejected | partially_filled | filled | cancel_pending | cancelled
    # | expired (unfilled at the close) | send_failed (never reached the broker)
    status: Mapped[str] = mapped_column(Text)
    ordered_at: Mapped[datetime] = mapped_column(Time, index=True)
    order_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    order_qty: Mapped[int] = mapped_column(BigInteger)
    filled_qty: Mapped[int] = mapped_column(BigInteger, server_default="0")
    avg_fill_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    filled_at: Mapped[datetime | None] = mapped_column(Time)
    broker_order_no: Mapped[str | None] = mapped_column(Text)
    broker_order_date: Mapped[date | None] = mapped_column(Date)
    broker_raw: Mapped[dict | None] = mapped_column(JSONB)
    # Where an imported row came from, such as "myfin:orders:123". A second import updates the same row.
    import_key: Mapped[str | None] = mapped_column(Text, unique=True)


class Fill(Base):
    """A fill as the broker reported it. granularity says whether it is one fill or the total of an order."""

    __tablename__ = "fills"
    __table_args__ = (UniqueConstraint("account_id", "fill_key"),)
    fill_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.order_id", ondelete="SET NULL"), index=True)
    # The broker's identity of the fill. The same fill seen twice is one row.
    fill_key: Mapped[str] = mapped_column(Text)
    executed_at: Mapped[datetime] = mapped_column(Time, index=True)
    symbol: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    side: Mapped[str] = mapped_column(Text)
    qty: Mapped[int] = mapped_column(BigInteger)
    price_krw: Mapped[Decimal] = mapped_column(Numeric)
    amount_krw: Mapped[Decimal] = mapped_column(Numeric)
    source: Mapped[str] = mapped_column(Text)
    granularity: Mapped[str] = mapped_column(Text)  # single | order_total
    broker_raw: Mapped[dict | None] = mapped_column(JSONB)
    import_key: Mapped[str | None] = mapped_column(Text, unique=True)


class RealizedMatch(Base):
    """A sold quantity paired with the buy it closes, and the profit of that pair."""

    __tablename__ = "realized_matches"
    match_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(Text)
    entry_order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.order_id", ondelete="SET NULL"))
    exit_order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.order_id", ondelete="SET NULL"))
    entry_source: Mapped[str] = mapped_column(Text)
    exit_source: Mapped[str] = mapped_column(Text)
    # 매매 방식: auto, personal, mixed or unknown.
    method: Mapped[str] = mapped_column(Text)
    entry_at: Mapped[datetime | None] = mapped_column(Time)
    exit_at: Mapped[datetime] = mapped_column(Time, index=True)
    entry_price_krw: Mapped[Decimal] = mapped_column(Numeric)
    exit_price_krw: Mapped[Decimal] = mapped_column(Numeric)
    qty: Mapped[int] = mapped_column(BigInteger)
    gross_pnl_krw: Mapped[Decimal] = mapped_column(Numeric)
    net_pnl_krw: Mapped[Decimal] = mapped_column(Numeric)
    return_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    fee_krw: Mapped[Decimal] = mapped_column(Numeric, server_default="0")
    tax_krw: Mapped[Decimal] = mapped_column(Numeric, server_default="0")
    import_key: Mapped[str | None] = mapped_column(Text, unique=True)


class AccountDaily(Base):
    """The account at the end of each day, for the asset trend. One row per account and day."""

    __tablename__ = "account_daily"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    equity_krw: Mapped[Decimal] = mapped_column(Numeric)
    cash_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    as_of: Mapped[datetime] = mapped_column(Time)


class PositionDaily(Base):
    """A holding at the end of each day, for the profit trend of one stock."""

    __tablename__ = "position_daily"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str | None] = mapped_column(Text)
    position_qty: Mapped[int] = mapped_column(BigInteger)
    avg_price_krw: Mapped[Decimal] = mapped_column(Numeric)
    close_price_krw: Mapped[Decimal] = mapped_column(Numeric)
    value_krw: Mapped[Decimal] = mapped_column(Numeric)
    valuation_pnl_krw: Mapped[Decimal] = mapped_column(Numeric)


class JournalDay(Base):
    """The investor's journal of one day. content keeps the memo and the notes per stock as the screen wrote them."""

    __tablename__ = "journal_days"
    __table_args__ = (UniqueConstraint("user_id", "trade_date"),)
    journal_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    trade_date: Mapped[date] = mapped_column(Date)
    content: Mapped[dict] = mapped_column(JSONB)
    # The trades of that day as they were when the journal was written.
    trades_snapshot: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)  # draft | saved
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    import_key: Mapped[str | None] = mapped_column(Text, unique=True)
    reviews: Mapped[list["JournalReview"]] = relationship(order_by="JournalReview.review_id", cascade="all, delete-orphan")


class JournalReview(Base):
    """What the investor learned later about a day, written after the result was known.

    A review is added beside the journal of the day and never changes it. While a journal has a review, the journal
    itself can not be rewritten: what was first written stays as it was.
    """

    __tablename__ = "journal_reviews"
    __table_args__ = (CheckConstraint("length(text) BETWEEN 1 AND 5000", name="ck_journal_reviews_text"),)
    review_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal_days.journal_id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class WatchGroup(Base):
    __tablename__ = "watch_groups"
    __table_args__ = (UniqueConstraint("user_id", "name"),)
    group_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    name: Mapped[str] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())

    items: Mapped[list["WatchItem"]] = relationship(cascade="all, delete-orphan", order_by="WatchItem.sort_order")


class WatchItem(Base):
    __tablename__ = "watch_items"
    group_id: Mapped[int] = mapped_column(ForeignKey("watch_groups.group_id", ondelete="CASCADE"), primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str | None] = mapped_column(Text)
    memo: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(server_default="0")
    # The price when the stock was added, to see how it moved since.
    registered_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    added_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class Strategy(Base):
    """A way of trading with a name. Its rules are a module of the private folder of the server (app/strategy/__init__.py)."""

    __tablename__ = "strategies"
    # Archived: kept for later, out of the strategy list. The three archive columns are set together or not at all.
    __table_args__ = (CheckConstraint("(archived_at IS NULL) = (archive_category IS NULL) AND (archived_at IS NULL) = (archive_reason IS NULL)", name="ck_strategies_archive_set"),
                      CheckConstraint("archive_category IN ('no_alpha', 'superseded', 'other')", name="ck_strategies_archive_category"),
                      CheckConstraint("length(archive_reason) BETWEEN 1 AND 2000", name="ck_strategies_archive_reason"))
    strategy_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    # Names the module of the rules: example_high.
    key: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default="")
    # The investor who put the strategy together from factors. None for a strategy of the code, which everyone has.
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    # When it was archived, why in one word (no_alpha: the check found no edge, superseded: another strategy does its job, other),
    # and the evidence in words. The history of archiving and taking out is in the audit log.
    archived_at: Mapped[datetime | None] = mapped_column(Time)
    archive_category: Mapped[str | None] = mapped_column(Text)
    archive_reason: Mapped[str | None] = mapped_column(Text)
    versions: Mapped[list["StrategyVersion"]] = relationship(order_by="StrategyVersion.version_no", cascade="all, delete-orphan")


class StrategyVersion(Base):
    """The rules with every number fixed. A changed number is a new version, which has to pass its own backtest."""

    __tablename__ = "strategy_versions"
    __table_args__ = (UniqueConstraint("strategy_id", "version_no"),)
    version_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategies.strategy_id", ondelete="CASCADE"))
    version_no: Mapped[int] = mapped_column()
    params: Mapped[dict] = mapped_column(JSONB)
    note: Mapped[str] = mapped_column(Text, server_default="")
    # untested: no formal backtest yet. passed, failed: the verdict of the newest formal backtest.
    status: Mapped[str] = mapped_column(Text, server_default="untested")
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class BacktestRun(Base):
    """One replay of a strategy version over a period, with the simulated account and the criteria it was judged by."""

    __tablename__ = "backtest_runs"
    run_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("strategy_versions.version_id", ondelete="CASCADE"), index=True)
    # research: to learn. formal: its verdict becomes the status of the version.
    purpose: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="queued")  # queued | running | succeeded | failed
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    # {"kind": "watch_group", "group_id": "3", "name": ..., "symbols": [...]} or {"kind": "symbols", "symbols": [...]}. The symbols are fixed when the run starts.
    universe: Mapped[dict] = mapped_column(JSONB)
    # Only stocks the institutions and foreigners both bought that day. The record exists for part of the history.
    supply_filter: Mapped[bool] = mapped_column(server_default="false")
    account: Mapped[dict] = mapped_column(JSONB)
    criteria: Mapped[dict] = mapped_column(JSONB)
    metrics: Mapped[dict | None] = mapped_column(JSONB)
    verdict: Mapped[str | None] = mapped_column(Text)  # passed | failed
    # One row per criterion: {"name", "required", "measured", "passed"}.
    verdict_detail: Mapped[list | None] = mapped_column(JSONB)
    progress_pct: Mapped[int] = mapped_column(server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(Time)
    trades: Mapped[list["BacktestTrade"]] = relationship(order_by="BacktestTrade.seq", cascade="all, delete-orphan")


class BacktestTrade(Base):
    __tablename__ = "backtest_trades"
    run_id: Mapped[int] = mapped_column(ForeignKey("backtest_runs.run_id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date)
    symbol: Mapped[str] = mapped_column(Text)
    signal_at: Mapped[str] = mapped_column(Text)  # HH:MM
    entry_at: Mapped[str] = mapped_column(Text)
    exit_at: Mapped[str] = mapped_column(Text)
    # The day of the sale, when it is not the day of the entry: a swing trade.
    exit_date: Mapped[date | None] = mapped_column(Date)
    entry_price_krw: Mapped[Decimal] = mapped_column(Numeric)
    exit_price_krw: Mapped[Decimal] = mapped_column(Numeric)
    qty: Mapped[int] = mapped_column(BigInteger)
    stop_pct: Mapped[Decimal] = mapped_column(Numeric)
    trail_pct: Mapped[Decimal] = mapped_column(Numeric)
    exit_reason: Mapped[str] = mapped_column(Text)  # stop | trail | time
    net_pnl_krw: Mapped[Decimal] = mapped_column(Numeric)
    return_pct: Mapped[Decimal] = mapped_column(Numeric)


class ComboTrial(Base):
    """A trial of rule combinations: every entry set with every exit, backtested over a chosen period and a later one that checks it."""

    __tablename__ = "combo_trials"
    __table_args__ = (CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed')", name="ck_combo_trials_status"),)
    trial_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(Text, server_default="queued")
    # What was asked: {"entries": ["cond.trend_up;u.roc.7>=1", ...], "exits": [{"hold_days": 0}, ...], "high_days", "select": [start, end],
    # "check": [start, end], "universe": {"kind", "name", "symbols"}, "account": {...}}. The symbols are fixed when the trial starts.
    request: Mapped[dict] = mapped_column(JSONB)
    # One row a combination: {"index", "rules", "description", "hold_days", "select": {...}, "check": {...}, "reason", "strategy_id"}.
    # reason is the first of select_loss, check_loss, drawdown, few_trades that holds, or null when none does.
    results: Mapped[list | None] = mapped_column(JSONB)
    progress_pct: Mapped[int] = mapped_column(server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(Time)


class ResearchCandidate(Base):
    """A rule the investor is looking into before it is a strategy: where it came from and what was changed for this market."""

    __tablename__ = "research_candidates"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_research_candidates_user_name"),
                      CheckConstraint("status IN ('open', 'adopted', 'rejected')", name="ck_research_candidates_status"))
    candidate_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    # Where the rule was found (a repository, a paper, a book) and which revision of it was read.
    source: Mapped[str] = mapped_column(Text)
    revision: Mapped[str | None] = mapped_column(Text)
    original_rule: Mapped[str] = mapped_column(Text)
    # What was changed to use it on Korean stocks.
    local_changes: Mapped[str | None] = mapped_column(Text)
    hypothesis: Mapped[str | None] = mapped_column(Text)
    # open: still being looked into. adopted or rejected: the investor's decision, with the time it was made.
    status: Mapped[str] = mapped_column(Text, server_default="open")
    decided_at: Mapped[datetime | None] = mapped_column(Time)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    validations: Mapped[list["CandidateValidation"]] = relationship(order_by="CandidateValidation.validation_id", cascade="all, delete-orphan")


class CandidateValidation(Base):
    """One row of a candidate's validation table: a backtest of it, a backtest to compare with over the same period, and a case where it failed."""

    __tablename__ = "candidate_validations"
    validation_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("research_candidates.candidate_id", ondelete="CASCADE"), index=True)
    # The runs go when their strategy is deleted. The row then keeps its words and loses its numbers.
    run_id: Mapped[int | None] = mapped_column(ForeignKey("backtest_runs.run_id", ondelete="SET NULL"), index=True)
    compare_run_id: Mapped[int | None] = mapped_column(ForeignKey("backtest_runs.run_id", ondelete="SET NULL"), index=True)
    counter_example: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class SupplyLeader(Base):
    """A stock that institutions and foreigners both bought on a day, as recorded that morning."""

    __tablename__ = "supply_leaders"
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    source: Mapped[str] = mapped_column(Text)


class TradingControl(Base):
    """The switch over every automatic order. One row. While halted, nothing is sent for any account."""

    __tablename__ = "trading_control"
    control_id: Mapped[int] = mapped_column(primary_key=True)  # always 1
    # A new server starts halted. The investor lifts the halt on purpose.
    halted: Mapped[bool] = mapped_column(server_default="true")
    reason: Mapped[str | None] = mapped_column(Text)
    changed_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    # When the watcher last finished a round. Old means it is not running, whatever the switches say.
    watcher_seen_at: Mapped[datetime | None] = mapped_column(Time)


class AccountTradingSetting(Base):
    """What automatic trading may do in one account. Without a row the account trades nothing."""

    __tablename__ = "account_trading_settings"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), primary_key=True)
    auto_enabled: Mapped[bool] = mapped_column(server_default="false")
    # The largest amount of one order.
    max_order_krw: Mapped[Decimal] = mapped_column(Numeric)
    # Automatic trading stops for the day when its realized and open loss of the day reaches this. None: no limit.
    daily_loss_limit_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    updated_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class AccountStop(Base):
    """An automatic stop of one account. New entries are refused until the investor resolves it."""

    __tablename__ = "account_stops"
    stop_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), index=True)
    stop_type: Mapped[str] = mapped_column(Text)  # daily_loss | order_failures
    reason: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(Time)


class StrategyAssignment(Base):
    """A strategy version put to work in an account: its budget, the stocks it may pick from, and how many it may hold."""

    __tablename__ = "strategy_assignments"
    assignment_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("strategy_versions.version_id"))
    # watch_group: the stocks of the watch group. bars_all: every stock that has minute bars, about a thousand.
    universe: Mapped[str] = mapped_column(Text, server_default="watch_group")
    watch_group_id: Mapped[int | None] = mapped_column(ForeignKey("watch_groups.group_id", ondelete="SET NULL"))
    budget_krw: Mapped[Decimal] = mapped_column(Numeric)
    max_positions: Mapped[int] = mapped_column()
    enabled: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class AccountRatioLimit(Base):
    """The largest amount of one order as a share of what the account is worth. Without a row the fixed amount applies."""

    __tablename__ = "account_ratio_limits"
    __table_args__ = (CheckConstraint("max_order_pct > 0 AND max_order_pct <= 100", name="ck_account_ratio_limits_pct"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), primary_key=True)
    max_order_pct: Mapped[Decimal] = mapped_column(Numeric)
    updated_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class AssignmentRatioLimit(Base):
    """The budget of an assignment as a share of what its account is worth. Without a row the fixed budget applies."""

    __tablename__ = "assignment_ratio_limits"
    __table_args__ = (CheckConstraint("budget_pct > 0 AND budget_pct <= 100", name="ck_assignment_ratio_limits_pct"),)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("strategy_assignments.assignment_id", ondelete="CASCADE"), primary_key=True)
    budget_pct: Mapped[Decimal] = mapped_column(Numeric)
    updated_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class TradeCandidate(Base):
    """A stock a wide assignment may buy today, with the price it has to pass. Chosen each morning from the daily bars."""

    __tablename__ = "trade_candidates"
    assignment_id: Mapped[int] = mapped_column(ForeignKey("strategy_assignments.assignment_id", ondelete="CASCADE"), primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    line_krw: Mapped[Decimal] = mapped_column(Numeric)


SKIP_REASONS = ("restricted", "rate_product", "risk_disclosure", "not_eligible", "price_break", "no_history", "held", "over_limit", "not_near", "no_quote")


class TradePlanSkip(Base):
    """A stock an assignment could have planned on a day and did not, with the newest reason why.

    The planner writes a row when it passes a stock over and removes it when the stock gets its plan after all, so a
    day ends with one row for each candidate that never became a plan. The row outlives its assignment, as a plan does.
    """

    __tablename__ = "trade_plan_skips"
    __table_args__ = (UniqueConstraint("assignment_id", "symbol", "trade_date", name="uq_trade_plan_skips_assignment_symbol_day"),
                      CheckConstraint("reason IN ('restricted', 'rate_product', 'risk_disclosure', 'not_eligible', 'price_break', 'no_history', 'held', 'over_limit', 'not_near', 'no_quote')", name="ck_trade_plan_skips_reason"),
                      Index("ix_trade_plan_skips_account_day", "account_id", "trade_date"))
    skip_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"))
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("strategy_assignments.assignment_id", ondelete="SET NULL"))
    # The rows of a version go with it when a strategy the investor built is deleted.
    version_id: Mapped[int] = mapped_column(ForeignKey("strategy_versions.version_id", ondelete="CASCADE"), index=True)
    trade_date: Mapped[date] = mapped_column(Date)
    symbol: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    # risk_disclosure: a risk disclosure in the last 30 days, for an investor who turned that exclusion on.
    # restricted: halted, managed or in liquidation trading. not_eligible: the strategy's own condition on the stock's earlier days.
    # price_break: a split or a change of price basis in the days the rules read. no_history: too few daily bars for a stop.
    # held: an open plan of the account already has the stock. over_limit: beyond the number of stocks or plans the assignment may watch.
    # not_near: a wide candidate whose price did not come close to its line. no_quote: its price could not be read.
    reason: Mapped[str] = mapped_column(Text)
    # What the reason was measured against, such as {"line_krw": 12300} or {"limit": 30}.
    detail: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class TradePlan(Base):
    """One attempt to buy and sell one stock in one account. It sells only what it bought."""

    __tablename__ = "trade_plans"
    # An assignment makes one plan for a stock on a day. Plans made by hand have no assignment and are not bound by this.
    __table_args__ = (UniqueConstraint("assignment_id", "symbol", "trade_date", name="uq_trade_plans_assignment_symbol_day"),)
    plan_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), index=True)
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("strategy_assignments.assignment_id", ondelete="SET NULL"))
    # None for a plan the investor made by hand.
    version_id: Mapped[int | None] = mapped_column(ForeignKey("strategy_versions.version_id"))
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    symbol: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    # waiting | entering | holding | exiting | closed
    state: Mapped[str] = mapped_column(Text, server_default="waiting", index=True)
    # Why it closed: expired, unfilled, stop, trail, time, manual, refused.
    close_reason: Mapped[str | None] = mapped_column(Text)
    # The budget this plan sizes from, the price it enters above, and the highest price it will pay.
    budget_krw: Mapped[Decimal] = mapped_column(Numeric)
    line_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    chase_limit_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    stop_pct: Mapped[Decimal] = mapped_column(Numeric)
    trail_pct: Mapped[Decimal] = mapped_column(Numeric)
    exit_time: Mapped[str] = mapped_column(Text, server_default="15:20")  # HH:MM
    # Trading days the position may be kept after trade_date. 0: sold the same day. The closing time applies on the last day.
    hold_days: Mapped[int] = mapped_column(server_default="0")
    # Optional stepped profit-preservation config for holding protection plans (steps with trigger_pct, floor_pct, sell_pct).
    profit_guard: Mapped[dict | None] = mapped_column(JSONB)
    close_stop: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    # What the plan holds now and what it paid for it on average. Both come from fills, never from the intention.
    held_qty: Mapped[int] = mapped_column(BigInteger, server_default="0")
    avg_entry_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    highest_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    # The start of the last minute whose bar was checked against the stops. The next check begins after it, so a minute
    # that was missed is still looked at.
    watched_at: Mapped[datetime | None] = mapped_column(Time)
    bought_krw: Mapped[Decimal] = mapped_column(Numeric, server_default="0")
    sold_krw: Mapped[Decimal] = mapped_column(Numeric, server_default="0")
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(Time)
    intents: Mapped[list["OrderIntent"]] = relationship(order_by="OrderIntent.intent_id", cascade="all, delete-orphan")
    events: Mapped[list["TradePlanEvent"]] = relationship(order_by="TradePlanEvent.event_id", cascade="all, delete-orphan")


class TradePlanEvent(Base):
    """Something that happened to a plan: a state change, an order held back and why, a fill."""

    __tablename__ = "trade_plan_events"
    event_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("trade_plans.plan_id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    kind: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict | None] = mapped_column(JSONB)


class OrderIntent(Base):
    """One order a plan wants to send. It is stored before anything is sent, and it is sent at most once.

    An intent that is not finished holds a seat, as a booked seat does. The database refuses a second one: one live
    order for a plan and a purpose, and one live buy for a stock of an account, whichever plan or process asks.
    """

    __tablename__ = "order_intents"
    __table_args__ = (
        UniqueConstraint("plan_id", "purpose", "sequence"),
        Index("uq_order_intents_plan_seat", "plan_id", "purpose", unique=True, postgresql_where="status IN ('created', 'held', 'sending', 'unknown', 'accepted')"),
        Index("uq_order_intents_entry_seat", "account_id", "symbol", unique=True,
              postgresql_where="purpose = 'entry' AND status IN ('created', 'held', 'sending', 'unknown', 'accepted')"),
    )
    intent_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("trade_plans.plan_id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(Text)  # entry | exit
    sequence: Mapped[int] = mapped_column()
    side: Mapped[str] = mapped_column(Text)  # buy | sell
    symbol: Mapped[str] = mapped_column(Text)
    qty: Mapped[int] = mapped_column(BigInteger)
    limit_price_krw: Mapped[Decimal] = mapped_column(Numeric)
    # The price the decision saw: the close of the minute that called for this order. The limit is set off it, so the
    # fills are measured against this and not against the limit. None for an order made by hand.
    expected_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    # created: not tried yet. held: a check refused it, it may be tried again. sending: the call is on its way.
    # unknown: the call ended without an answer, so the broker may or may not have the order.
    # accepted: the broker gave an order number. rejected: the broker refused. cancelled: withdrawn before any call.
    status: Mapped[str] = mapped_column(Text, server_default="created", index=True)
    hold_reason: Mapped[str | None] = mapped_column(Text)
    # How many readings of the broker's order list in a row did not show an order in doubt.
    absent_count: Mapped[int] = mapped_column(server_default="0")
    broker_order_no: Mapped[str | None] = mapped_column(Text)
    broker_order_date: Mapped[date | None] = mapped_column(Date)
    # What the broker needs to cancel this order, such as the branch number of KIS.
    broker_ref: Mapped[dict | None] = mapped_column(JSONB)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.order_id", ondelete="SET NULL"))
    # Fills of this order already counted into the plan, so a fill read twice is counted once.
    applied_qty: Mapped[int] = mapped_column(BigInteger, server_default="0")
    applied_krw: Mapped[Decimal] = mapped_column(Numeric, server_default="0")
    # For an exit: what called for it (stop, trail, time, manual). It becomes the plan's close reason.
    reason: Mapped[str | None] = mapped_column(Text)
    # Why it was made, as the investor reads it in alerts and the order history. Written once, when the order is decided.
    # NULL for intents from before this column.
    why: Mapped[str | None] = mapped_column(Text)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(Time)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(Time)


class MarketDay(Base):
    """Whether the market opens on a day, as the broker's calendar says. Days it has not listed are not here."""

    __tablename__ = "market_days"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    is_open: Mapped[bool] = mapped_column()
    checked_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class NotificationChannel(Base):
    """A Discord or Slack webhook an investor wants messages sent to. The address is a secret: whoever has it can post there."""

    __tablename__ = "notification_channels"
    channel_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    kind: Mapped[str] = mapped_column(Text)  # discord | slack
    url_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    # What the screens show instead of the address: its last four characters.
    url_hint: Mapped[str] = mapped_column(Text)
    # The kinds of notification this channel wants, from notify.KINDS.
    events: Mapped[list] = mapped_column(JSONB)
    enabled: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    last_sent_at: Mapped[datetime | None] = mapped_column(Time)
    last_error: Mapped[str | None] = mapped_column(Text)


class Notification(Base):
    """Something an investor should hear about. It is stored with the change that caused it and sent afterwards."""

    __tablename__ = "notifications"
    notification_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    # No foreign key: the record must outlive a deleted account.
    account_id: Mapped[int | None] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    # Two notifications with the same key are one: the second is dropped.
    dedupe_key: Mapped[str | None] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    # pending | sent | failed | skipped (no channel wanted it)
    status: Mapped[str] = mapped_column(Text, server_default="pending", index=True)
    attempts: Mapped[int] = mapped_column(server_default="0")
    sent_at: Mapped[datetime | None] = mapped_column(Time)
    error: Mapped[str | None] = mapped_column(Text)


class SupplySnapshot(Base):
    """What foreigners and institutions had bought of a stock by a time of day, as the broker estimated it then.

    Kept as it was read, several times a day, so a strategy can later be tested with what was known at each time.
    """

    __tablename__ = "supply_snapshots"
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    # The time the reading was due, as HHMM: 0935, 1005, 1125, 1325, 1435, 1535.
    slot: Mapped[str] = mapped_column(Text, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, server_default="")
    price_krw: Mapped[Decimal] = mapped_column(Numeric)
    # Net bought shares, and net bought amount in million won. Negative: net sold.
    foreign_qty: Mapped[int] = mapped_column(BigInteger)
    institution_qty: Mapped[int] = mapped_column(BigInteger)
    foreign_mkrw: Mapped[int] = mapped_column(BigInteger)
    institution_mkrw: Mapped[int] = mapped_column(BigInteger)
    taken_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class IntradayEstimate(Base):
    """One stock's net buying by foreigners and institutions during one day, as the exchange's running estimate gave it.

    Read from Korea Investment's per-stock estimate (HHPTJ04160200), the same numbers its supply ranking shows. It is
    published five times a day and given for today only, so a day is read on that day. Shares, cumulative from the open.
    """

    __tablename__ = "intraday_estimates"
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    # The time the estimate is published for, HHMM: 0930, 1000, 1120, 1320, 1430.
    at: Mapped[str] = mapped_column(Text, primary_key=True)
    foreign_qty: Mapped[int] = mapped_column(BigInteger)
    institution_qty: Mapped[int] = mapped_column(BigInteger)
    read_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class IntradayInvestor(Base):
    """One stock's net buying by kind of investor during one day, as Kiwoom's intraday chart (ka10064) gave it.

    Kiwoom gives the day only while it lasts and until the next one begins: a day that was not read then can not be
    read later. The numbers are the broker's running estimates in million won, cumulative from the open.

    Only the parts of the institutions are used. Its institutions agree with the exchange's estimate, but its
    foreigners do not: on 2026-12-08 they had the opposite sign of the estimate and of the close for Samsung Electronics
    and SK hynix. They are kept as read and not shown.
    """

    __tablename__ = "intraday_investors"
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    # The time of the estimate, HHMM. A day has a few: when the broker published one.
    at: Mapped[str] = mapped_column(Text, primary_key=True)
    foreign_mkrw: Mapped[int] = mapped_column(BigInteger)
    institution_mkrw: Mapped[int] = mapped_column(BigInteger)
    # Parts of the institutions, and the two other kinds the chart names.
    trust_mkrw: Mapped[int] = mapped_column(BigInteger)
    insurance_mkrw: Mapped[int] = mapped_column(BigInteger)
    bank_mkrw: Mapped[int] = mapped_column(BigInteger)
    pension_mkrw: Mapped[int] = mapped_column(BigInteger)
    corporate_mkrw: Mapped[int] = mapped_column(BigInteger)
    state_mkrw: Mapped[int] = mapped_column(BigInteger)
    read_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class InvestorDaily(Base):
    """What foreigners and institutions net bought of a stock on a day, as the broker reports it after the close."""

    __tablename__ = "investor_daily"
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    close_krw: Mapped[Decimal] = mapped_column(Numeric)
    # Net bought shares, and net bought amount in million won. Negative: net sold.
    foreign_qty: Mapped[int] = mapped_column(BigInteger)
    institution_qty: Mapped[int] = mapped_column(BigInteger)
    foreign_mkrw: Mapped[int] = mapped_column(BigInteger)
    institution_mkrw: Mapped[int] = mapped_column(BigInteger)
    # Net bought amount of other corporations (corporate buybacks and affiliates), in million won. Nullable until ka10060 fills it.
    etc_corp_mkrw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class ThemeDay(Base):
    """One theme on one day, as the broker ranked it: how its stocks moved. Kept raw, so "leading" can be defined later."""

    __tablename__ = "theme_days"
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    # When it was read: 0930 (half an hour into the day), 1100 (from 2026-12-21) or close (after the market closed).
    slot: Mapped[str] = mapped_column(Text, primary_key=True)
    theme_code: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    stock_count: Mapped[int] = mapped_column()
    rising_count: Mapped[int] = mapped_column()
    falling_count: Mapped[int] = mapped_column()
    # Average change of the theme's stocks on the day, and the broker's return of the theme over its period.
    change_pct: Mapped[Decimal] = mapped_column(Numeric)
    period_return_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    # The highest-turnover member in this reading. Historical snapshots may lack these fields.
    leader_symbol: Mapped[str | None] = mapped_column(Text)
    leader_name: Mapped[str | None] = mapped_column(Text)
    leader_turnover_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    leader_change_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    # The stocks the broker names for the theme, as text.
    main_stocks: Mapped[str] = mapped_column(Text, server_default="")
    # What was traded in the theme's stocks from the open to the reading: price times volume, summed. None when it was not read.
    turnover_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    source: Mapped[str] = mapped_column(Text)  # kiwoom | myfin
    read_at: Mapped[datetime | None] = mapped_column(Time)


class OpenTurnover(Base):
    """What was traded in one stock in the first half hour of one day, and how far it had moved by then.

    The leading themes compare a day's half hour with the stock's usual one (app/market/open_money.py). On the day it
    comes from the 09:30 theme reading (price now times volume so far); after the close the minute bars replace it with
    the sum of 09:00 to 09:29.
    """

    __tablename__ = "open_turnovers"
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    turnover_krw: Mapped[Decimal] = mapped_column(Numeric)
    # Change from the close before, at the end of the half hour. None when the close before is not known.
    change_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    source: Mapped[str] = mapped_column(Text)  # kiwoom_0930 | minutes
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ThemeStock(Base):
    """A stock in one of the broker's themes, as the newest reading of the theme listed it. A stock is in several themes."""

    __tablename__ = "theme_stocks"
    __table_args__ = (Index("ix_theme_stocks_symbol", "symbol"),)
    theme_code: Mapped[str] = mapped_column(Text, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    # The theme's name and the stock's name at that reading, so a list reads without a join.
    theme_name: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, server_default="")
    # The day of the reading that last listed the stock in the theme.
    seen_on: Mapped[date] = mapped_column(Date)


class ThemeStockDay(Base):
    """Which stocks a theme held at one reading of a day, kept for every reading. theme_stocks keeps only the newest list,
    so research on a past day needs this one to know the members as they were then and not as they are now."""

    __tablename__ = "theme_stock_days"
    __table_args__ = (
        CheckConstraint("slot IN ('0930', '1100', 'close')", name="ck_theme_stock_days_slot"),
        Index("ix_theme_stock_days_symbol", "symbol", "trade_date"),
    )
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    slot: Mapped[str] = mapped_column(Text, primary_key=True)
    theme_code: Mapped[str] = mapped_column(Text, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)


class DartCorp(Base):
    """A listed company as DART knows it. DART asks for its own company code, not the stock code, so the pair is kept here."""

    __tablename__ = "dart_corps"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    corp_code: Mapped[str] = mapped_column(Text)
    corp_name: Mapped[str] = mapped_column(Text)
    # When the pair was last read from DART's company list. The list is read again when the newest of these is old.
    listed_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    # When the company's disclosures were last read. None: never read, so nothing is known about them.
    checked_at: Mapped[datetime | None] = mapped_column(Time)


class DartFinancial(Base):
    """One account as filed. Corrections have their own receipt numbers."""

    __tablename__ = "dart_financials"
    __table_args__ = (
        CheckConstraint("fs_div IN ('CFS', 'OFS')", name="ck_dart_financials_fs"),
        Index("ix_dart_financials_symbol_date", "symbol", "rcept_dt"),
    )
    corp_code: Mapped[str] = mapped_column(Text, primary_key=True)
    bsns_year: Mapped[int] = mapped_column(primary_key=True)
    reprt_code: Mapped[str] = mapped_column(Text, primary_key=True)
    rcept_no: Mapped[str] = mapped_column(Text, primary_key=True)
    fs_div: Mapped[str] = mapped_column(Text, primary_key=True)
    account: Mapped[str] = mapped_column(Text, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text)
    rcept_dt: Mapped[date] = mapped_column(Date)
    account_nm: Mapped[str] = mapped_column(Text)
    currency: Mapped[str | None] = mapped_column(Text)
    thstrm_dt: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal | None] = mapped_column(Numeric)
    ytd_amount: Mapped[Decimal | None] = mapped_column(Numeric)
    collected_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class DartShare(Base):
    """Annual share counts by security class, as filed."""

    __tablename__ = "dart_shares"
    __table_args__ = (
        CheckConstraint("reprt_code = '11011'", name="ck_dart_shares_annual"),
        Index("ix_dart_shares_symbol_date", "symbol", "rcept_dt"),
    )
    corp_code: Mapped[str] = mapped_column(Text, primary_key=True)
    bsns_year: Mapped[int] = mapped_column(primary_key=True)
    reprt_code: Mapped[str] = mapped_column(Text, primary_key=True)
    rcept_no: Mapped[str] = mapped_column(Text, primary_key=True)
    share_class: Mapped[str] = mapped_column(Text, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text)
    rcept_dt: Mapped[date] = mapped_column(Date)
    stlm_dt: Mapped[date | None] = mapped_column(Date)
    issued: Mapped[int | None] = mapped_column(BigInteger)
    treasury: Mapped[int | None] = mapped_column(BigInteger)
    circulating: Mapped[int | None] = mapped_column(BigInteger)
    collected_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class DartFinancialCheck(Base):
    """One completed lookup per company, including negative results."""

    __tablename__ = "dart_financial_checks"
    __table_args__ = (
        CheckConstraint("kind IN ('accounts', 'shares')", name="ck_dart_financial_checks_kind"),
        CheckConstraint("status IN ('saved', '013', 'missing', 'skipped')", name="ck_dart_financial_checks_status"),
    )
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    reprt_code: Mapped[str] = mapped_column(Text, primary_key=True)
    bsns_year: Mapped[int] = mapped_column(primary_key=True)
    corp_code: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text)
    checked_on: Mapped[date] = mapped_column(Date)


class DartFinancialDay(Base):
    """The two research endpoints share a daily allowance."""

    __tablename__ = "dart_financial_days"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    calls: Mapped[int] = mapped_column()
    blocked: Mapped[bool] = mapped_column(server_default="false")


# A disclosure whose report name holds one of these is a risk disclosure (리포트 명세서.md).
RISK_WORDS = ("유상증자", "감자", "거래정지", "관리종목", "상장폐지", "횡령", "배임", "불성실공시")


class Disclosure(Base):
    """One filing at DART about a listed company. Read for the stocks investors hold or watch."""

    __tablename__ = "disclosures"
    __table_args__ = (Index("ix_disclosures_symbol_date", "symbol", "rcept_dt"),)
    # DART's receipt number, 14 digits. The same filing read twice is one row.
    rcept_no: Mapped[str] = mapped_column(Text, primary_key=True)
    # The day DART received it: the day it became known.
    rcept_dt: Mapped[date] = mapped_column(Date)
    symbol: Mapped[str] = mapped_column(Text)
    corp_name: Mapped[str] = mapped_column(Text)
    report_nm: Mapped[str] = mapped_column(Text)
    # Who filed it: the company, or a shareholder reporting a holding.
    filer_name: Mapped[str] = mapped_column(Text, server_default="")
    is_risk: Mapped[bool] = mapped_column(server_default="false")
    # The risk words found in the report name, joined by a comma. None when it is not a risk disclosure.
    risk_words: Mapped[str | None] = mapped_column(Text)
    collected_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class MyfinRule(Base):
    """A trading rule of MyFin with the verdict of MyFin's own validation, copied for reference. Nothing trades from these rows."""

    __tablename__ = "myfin_rules"
    rule_key: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    timeframe: Mapped[str | None] = mapped_column(Text)  # DAILY | INTRADAY
    lifecycle: Mapped[str | None] = mapped_column(Text)
    validation_status: Mapped[str] = mapped_column(Text)  # PASSED | FAILED | PENDING
    description: Mapped[str] = mapped_column(Text, server_default="")
    # {"required", "bonus", "penalty", "factor_conditions", "exclusions", "invalidation", "exit", "entry", "slots"}
    definition: Mapped[dict] = mapped_column(JSONB)
    sample_size: Mapped[int] = mapped_column(server_default="0")
    profit_factor: Mapped[Decimal | None] = mapped_column(Numeric)
    mdd_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    # Average return of one trade after costs, and the same with MyFin's extra cost for stress.
    avg_return_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    stress_return_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    window_start: Mapped[date | None] = mapped_column(Date)
    window_end: Mapped[date | None] = mapped_column(Date)
    # Everything else MyFin recorded with the verdict.
    metrics: Mapped[dict | None] = mapped_column(JSONB)
    # Real trades MyFin attributed to the rule.
    real_trades: Mapped[int] = mapped_column(server_default="0")
    real_net_pnl_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    real_avg_return_pct: Mapped[Decimal | None] = mapped_column(Numeric)


class DailyBar(Base):
    """One stock on one day, made from its minute bars of 09:00 to 15:30. What factors are computed from."""

    __tablename__ = "daily_bars"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    open_krw: Mapped[Decimal] = mapped_column(Numeric)
    high_krw: Mapped[Decimal] = mapped_column(Numeric)
    low_krw: Mapped[Decimal] = mapped_column(Numeric)
    close_krw: Mapped[Decimal] = mapped_column(Numeric)
    volume: Mapped[int] = mapped_column(BigInteger)
    # The sum of close times volume of each minute: the money traded.
    turnover_krw: Mapped[Decimal] = mapped_column(Numeric)


class MarketDailyBar(Base):
    """Adjusted broker bars for market research. Live screens and assignments use DailyBar."""

    __tablename__ = "market_daily_bars"
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    open_krw: Mapped[Decimal] = mapped_column(Numeric)
    high_krw: Mapped[Decimal] = mapped_column(Numeric)
    low_krw: Mapped[Decimal] = mapped_column(Numeric)
    close_krw: Mapped[Decimal] = mapped_column(Numeric)
    volume: Mapped[int] = mapped_column(BigInteger)
    turnover_krw: Mapped[Decimal] = mapped_column(Numeric)
    adjusted: Mapped[bool] = mapped_column()
    read_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class FactorStat(Base):
    """How well a factor told stocks apart, measured on the research stocks. One row per factor: the newest measurement."""

    __tablename__ = "factor_stats"
    factor_key: Mapped[str] = mapped_column(Text, primary_key=True)
    computed_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    symbol_count: Mapped[int] = mapped_column()
    day_count: Mapped[int] = mapped_column()
    # Trading days a stock is held after the value is known: bought at the next open, sold at the close of the last day.
    horizon_days: Mapped[int] = mapped_column()
    # Mean over the days of the rank correlation between the value and the return after it.
    ic: Mapped[float | None] = mapped_column()
    # Mean IC over its standard deviation across the days: how steady it is.
    ic_ir: Mapped[float | None] = mapped_column()
    # Mean return after the value, in percent, of five groups of stocks from the smallest value to the largest.
    fifths: Mapped[list | None] = mapped_column(JSONB)
    # [{"month": "2026-05", "ic": 0.03}, ...], oldest first.
    monthly: Mapped[list | None] = mapped_column(JSONB)
    # Share of the top group that is replaced from one day to the next, in percent.
    turnover_pct: Mapped[float | None] = mapped_column()
    # For a condition: how often it held and the mean return after a day it held and after the others. None for a value.
    condition: Mapped[dict | None] = mapped_column(JSONB)


class UserFactor(Base):
    """A factor an investor registered: one of the formulas of factors.TEMPLATES with a period and a name of their own.

    What it computes is in its key (factors.custom_key), so a rule that names it needs no row to be read. The row
    keeps the investor's name for it and makes it show among the factors a rule may use.
    """

    __tablename__ = "user_factors"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_user_factors_user_name"), UniqueConstraint("user_id", "formula", "period", name="uq_user_factors_user_formula_period"),
                      CheckConstraint("period BETWEEN 2 AND 120", name="ck_user_factors_period"))
    factor_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    formula: Mapped[str] = mapped_column(Text)
    period: Mapped[int] = mapped_column()
    # A changed definition would be a new version. So far a factor is registered once and not changed.
    definition_version: Mapped[int] = mapped_column(server_default="1")
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class CashFlow(Base):
    """Money that went into or out of an account without a trade: a transfer, a dividend, interest.

    A transfer is not profit, so the return of a period leaves it out. Income is profit and stays in.
    """

    __tablename__ = "cash_flows"
    __table_args__ = (UniqueConstraint("account_id", "source", "broker_ref", name="uq_cash_flows_broker_ref"), Index("ix_cash_flows_account_date", "account_id", "flow_date"),
                      CheckConstraint("amount_krw > 0", name="ck_cash_flows_amount"), CheckConstraint("direction in ('in', 'out')", name="ck_cash_flows_direction"),
                      CheckConstraint("category in ('transfer', 'income')", name="ck_cash_flows_category"))
    flow_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.account_id", ondelete="CASCADE"))
    flow_date: Mapped[date] = mapped_column(Date)
    direction: Mapped[str] = mapped_column(Text)  # in | out
    # transfer: moved by the investor between this account and outside. income: paid by holdings or the broker.
    category: Mapped[str] = mapped_column(Text)
    amount_krw: Mapped[Decimal] = mapped_column(Numeric)
    # What the broker called it, or the investor's note of a row entered by hand.
    remark: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)  # kiwoom | manual
    # The broker's own number of the row, so reading the same days again adds nothing. None for a row entered by hand.
    broker_ref: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class Report(Base):
    """One report: a week of trading, one stock, or the portfolio. The server computes `facts`; the titles and prose sit in `body`."""

    __tablename__ = "reports"
    report_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(Text)  # weekly | stock | portfolio
    symbol: Mapped[str | None] = mapped_column(Text)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    # The line the list shows: the report's conclusion.
    title: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(Text, server_default="writing")  # writing | done | failed
    # Every number the report shows, as the server computed it.
    facts: Mapped[dict | None] = mapped_column(JSONB)
    # The disclosures and news the report read.
    sources: Mapped[list | None] = mapped_column(JSONB)
    # The titles and sentences, keyed by section.
    body: Mapped[dict | None] = mapped_column(JSONB)
    # Conditions to judge later, and how they turned out.
    checks: Mapped[list | None] = mapped_column(JSONB)
    # Data that could not be read, numbers that could not be confirmed.
    warnings: Mapped[list | None] = mapped_column(JSONB)
    # Who wrote the sentences: "rule" (the server), or the AI service and its model.
    ai_provider: Mapped[str | None] = mapped_column(Text)
    ai_model: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column()
    output_tokens: Mapped[int | None] = mapped_column()
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(Time)


class ReportCheck(Base):
    """One condition a stock report left to be judged later from the daily bars. The rule writes it; nothing rewrites it after.

    The day counted is a trading day of the stock: the check is judged on the `horizon_days`th daily bar after `made_on`.
    """

    __tablename__ = "report_checks"
    __table_args__ = (
        UniqueConstraint("report_id", "key"),
        CheckConstraint("kind IN ('close_above', 'above_ma', 'beats_index')", name="ck_report_checks_kind"),
        CheckConstraint("status IN ('pending', 'met', 'missed', 'void')", name="ck_report_checks_status"),
        CheckConstraint("horizon_days > 0", name="ck_report_checks_horizon"),
        # The collector asks for the checks that are due and still open.
        Index("ix_report_checks_pending_due", "due_on", postgresql_where="status = 'pending'"),
    )
    check_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.report_id", ondelete="CASCADE"))
    # The name of the condition within its report: ma20_5d, close_20d, kospi_20d.
    key: Mapped[str] = mapped_column(Text)
    symbol: Mapped[str] = mapped_column(Text)
    # close_above: the close is over threshold_krw. above_ma: the close is over its ma_days average. beats_index: the stock's return since made_on is over the index's.
    kind: Mapped[str] = mapped_column(Text)
    threshold_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    ma_days: Mapped[int | None] = mapped_column()
    index_name: Mapped[str | None] = mapped_column(Text)
    horizon_days: Mapped[int] = mapped_column()
    # The day of the daily bar the report was written from, its close, and the index's close on that day.
    made_on: Mapped[date] = mapped_column(Date)
    base_close_krw: Mapped[Decimal] = mapped_column(Numeric)
    base_index: Mapped[Decimal | None] = mapped_column(Numeric)
    # The day the check is expected to be judged, counted in weekdays. A holiday moves the judging later, never earlier.
    due_on: Mapped[date] = mapped_column(Date)
    # The condition as the rule wrote it, and the sentence a language model added to explain it.
    label: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    # pending | met | missed | void (the bars or the index needed to judge never came)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    judged_on: Mapped[date | None] = mapped_column(Date)
    judged_at: Mapped[datetime | None] = mapped_column(Time)
    # What was seen on the judging day: the close, and what it was held against (the average, or the index's return in percent).
    observed_close_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    observed_value: Mapped[Decimal | None] = mapped_column(Numeric)
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class MarketQuote(Base):
    """One day's close of something the whole market is read by: an index, the exchange rate, a bond yield, the night futures."""

    __tablename__ = "market_quotes"
    # kospi, kosdaq, nasdaq, sox, spx, usdkrw, us10y, kr3y, night_futures
    series: Mapped[str] = mapped_column(Text, primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[Decimal] = mapped_column(Numeric)
    # Only the night futures carry it: the last price against the day session's close, in percent.
    change_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    read_at: Mapped[datetime] = mapped_column(Time, server_default=func.now(), onupdate=func.now())


class MarketInvestorDay(Base):
    """What foreigners, institutions and individuals bought of a whole market on one day, net, in million won."""

    __tablename__ = "market_investor_days"
    market: Mapped[str] = mapped_column(Text, primary_key=True)  # kospi | kosdaq
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    foreign_mkrw: Mapped[int] = mapped_column(BigInteger)
    institution_mkrw: Mapped[int] = mapped_column(BigInteger)
    individual_mkrw: Mapped[int] = mapped_column(BigInteger)


class AiNote(Base):
    """A few sentences written for the investor to read: why a plan went as it did, a day of plans and passed-over
    candidates, or questions for looking back on a day. The rule writes them, and the chosen model rewrites them.

    A note decides nothing. One is kept for each plan, and one of each other kind for each investor and day: asking
    again writes over it.
    """

    __tablename__ = "ai_notes"
    __table_args__ = (CheckConstraint("kind IN ('plan', 'trade_day', 'journal_questions')", name="ck_ai_notes_kind"),
                      CheckConstraint("(kind = 'plan') = (plan_id IS NOT NULL)", name="ck_ai_notes_plan"),
                      Index("uq_ai_notes_plan", "plan_id", unique=True, postgresql_where="plan_id IS NOT NULL"),
                      Index("uq_ai_notes_user_kind_day", "user_id", "kind", "trade_date", unique=True, postgresql_where="plan_id IS NULL"))
    note_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(Text)  # plan | trade_day | journal_questions
    trade_date: Mapped[date] = mapped_column(Date)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("trade_plans.plan_id", ondelete="CASCADE"))
    # The sentences or questions, in the order they are read.
    lines: Mapped[list] = mapped_column(JSONB)
    # What the writer was given. It holds no amount of money and no account.
    facts: Mapped[dict | None] = mapped_column(JSONB)
    # What went wrong with the model's answer, such as a sentence thrown away for a number it was not given.
    warnings: Mapped[list | None] = mapped_column(JSONB)
    # Who wrote: None for the rule, or the AI service and its model.
    ai_provider: Mapped[str | None] = mapped_column(Text)
    ai_model: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column()
    output_tokens: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class DaytradeConfig(Base):
    """Real-time WebSocket daytrading runtime configuration for one owner user."""

    __tablename__ = "daytrade_configs"
    __table_args__ = (
        CheckConstraint("mode IN ('shadow', 'live')", name="ck_daytrade_configs_mode"),
        CheckConstraint("budget_krw > 0", name="ck_daytrade_configs_budget"),
        CheckConstraint("max_positions BETWEEN 1 AND 10", name="ck_daytrade_configs_positions"),
    )
    config_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), unique=True)
    enabled: Mapped[bool] = mapped_column(server_default="false")
    mode: Mapped[str] = mapped_column(Text, server_default="shadow")  # shadow | live
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.account_id", ondelete="SET NULL"), index=True)
    version_id: Mapped[int | None] = mapped_column(ForeignKey("strategy_versions.version_id", ondelete="SET NULL"), index=True)
    watch_group_id: Mapped[int | None] = mapped_column(ForeignKey("watch_groups.group_id", ondelete="SET NULL"), index=True)
    budget_krw: Mapped[Decimal] = mapped_column(Numeric, server_default="1000000")
    max_positions: Mapped[int] = mapped_column(server_default="3")
    updated_at: Mapped[datetime] = mapped_column(Time, server_default=func.now(), onupdate=func.now())


class DaytradeSession(Base):
    """Latest live WebSocket connection status, tick counters, and per-symbol ORB monitor state."""

    __tablename__ = "daytrade_sessions"
    __table_args__ = (
        CheckConstraint("status IN ('idle', 'connecting', 'connected', 'reconnecting', 'error', 'stopped')", name="ck_daytrade_sessions_status"),
        CheckConstraint("active_mode IN ('shadow', 'live')", name="ck_daytrade_sessions_mode"),
    )
    config_id: Mapped[int] = mapped_column(ForeignKey("daytrade_configs.config_id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(Text, server_default="idle")
    ws_connected: Mapped[bool] = mapped_column(server_default="false")
    subscribed_count: Mapped[int] = mapped_column(server_default="0")
    tick_count: Mapped[int] = mapped_column(BigInteger, server_default="0")
    last_tick_at: Mapped[datetime | None] = mapped_column(Time)
    heartbeat_at: Mapped[datetime | None] = mapped_column(Time)
    active_mode: Mapped[str] = mapped_column(Text, server_default="shadow")
    last_error: Mapped[str | None] = mapped_column(Text)
    watchlist_state: Mapped[list] = mapped_column(JSONB, server_default="[]")


class DaytradeEvent(Base):
    """Real-time breakout signal, shadow/live fill, and measured slippage audit record."""

    __tablename__ = "daytrade_events"
    __table_args__ = (
        CheckConstraint("mode IN ('shadow', 'live')", name="ck_daytrade_events_mode"),
        CheckConstraint("event_type IN ('signal', 'entry', 'exit', 'skip', 'error')", name="ck_daytrade_events_type"),
        Index("ix_daytrade_events_config_day_id", "config_id", "trade_date", "event_id"),
    )
    event_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    config_id: Mapped[int] = mapped_column(ForeignKey("daytrade_configs.config_id", ondelete="CASCADE"), index=True)
    trade_date: Mapped[date] = mapped_column(Date)
    symbol: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, server_default="")
    mode: Mapped[str] = mapped_column(Text)  # shadow | live
    event_type: Mapped[str] = mapped_column(Text)  # signal | entry | exit | skip | error
    reason: Mapped[str] = mapped_column(Text, server_default="")
    trigger_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    quoted_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    fill_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    slippage_bps: Mapped[Decimal | None] = mapped_column(Numeric)
    qty: Mapped[int] = mapped_column(server_default="0")
    pnl_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    return_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    latency_ms: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


class DaytradeObservation(Base):
    """Virtual trade of an observe-only daytrade variant. Never ordered and kept out of daytrade_events,
    so shadow totals and live orders do not see it."""

    __tablename__ = "daytrade_observations"
    __table_args__ = (
        CheckConstraint("mode IN ('shadow', 'live')", name="ck_daytrade_observations_mode"),
        CheckConstraint("event_type IN ('entry', 'exit', 'skip')", name="ck_daytrade_observations_type"),
        CheckConstraint("length(variant) BETWEEN 1 AND 40", name="ck_daytrade_observations_variant"),
        Index("ix_daytrade_observations_day_variant", "trade_date", "variant", "observation_id"),
    )
    observation_id: Mapped[int] = mapped_column(Id, Identity(always=True), primary_key=True)
    # Plain values, not foreign keys: creating the table must not lock daytrade_configs, and the
    # observation outlives a changed assignment.
    config_id: Mapped[int] = mapped_column(Id, index=True)
    assignment_id: Mapped[int | None] = mapped_column(Id)
    version_id: Mapped[int | None] = mapped_column(Id)
    trade_date: Mapped[date] = mapped_column(Date)
    variant: Mapped[str] = mapped_column(Text)  # gap_hold_15
    mode: Mapped[str] = mapped_column(Text)  # the master switch mode at that moment; nothing is ordered either way
    symbol: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, server_default="")
    event_type: Mapped[str] = mapped_column(Text)  # entry | exit | skip
    reason: Mapped[str] = mapped_column(Text, server_default="")
    signal_at: Mapped[datetime | None] = mapped_column(Time)
    gap_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    open_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    hold_low_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    hold_close_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    trigger_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    quoted_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    fill_price_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    slippage_bps: Mapped[Decimal | None] = mapped_column(Numeric)
    qty: Mapped[int] = mapped_column(server_default="0")
    stop_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    pnl_krw: Mapped[Decimal | None] = mapped_column(Numeric)
    return_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    # Exit of a position rebuilt after a restart: P/L left empty because the peak and quotes were lost.
    restored: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())


