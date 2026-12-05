"""Reconstruct the paper-only exit ledger from stored account closes, trades and regular-session bars."""
from bisect import bisect_right
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from functools import lru_cache
from typing import Literal

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import select

from .brokers.base import KST
from .config import settings
from .market import bars
from .models import Account, AccountDaily, AccountSnapshot, DailyBar, Fill, MarketDay, PaperStopRatio, PositionDaily, PositionSnapshot


class PaperExit(BaseModel):
    signal_date: date
    basis: Decimal
    mark: Decimal
    threshold: Decimal
    base_qty: int
    sell_pct: int = 100
    signal_qty: int
    remaining: int
    status: Literal["pending", "filled", "sold", "missing", "skipped"] = "pending"
    filled_at: datetime | None = None
    qty: int = 0
    price: Decimal | None = None


class PaperAccount(BaseModel):
    account_id: str
    alias: str
    as_of: date | None = None
    basis: Decimal | None = None
    mark: Decimal | None = None
    threshold: Decimal | None = None
    sell_pct: int = 100
    shadow_qty: int = 0
    events: list[PaperExit] = Field(default_factory=list)


class PaperStops(BaseModel):
    start: date | None
    loss_pct: Decimal | None
    accounts: list[PaperAccount]


def replay(account, days, closes, fills, opening, loss_pct, ratios=(), moment=None):
    """Track the difference between actually held and already sold on paper, in time order."""
    result = PaperAccount(account_id=str(account.account_id), alias=account.account_alias)
    times = [r.effective_at for r in ratios]

    def ratio_at(at):
        index = bisect_right(times, at) if at is not None else len(times)
        return ratios[index - 1].sell_pct if index else 100

    result.sell_pct = ratio_at(moment)
    gap = 0
    credited = 0
    partial_episode = False
    pending = None
    expected_live = None

    def size_pending(at):
        pending.sell_pct = ratio_at(at)
        pending.signal_qty = pending.base_qty * pending.sell_pct // 100
        pending.remaining = max(0, pending.signal_qty - credited)

    def real_sale(qty, when):
        nonlocal gap, pending, credited
        offset = min(gap, qty)
        gap -= offset
        if pending:
            credited += qty - offset
            if credited >= pending.base_qty:
                size_pending(when)
                pending.status = "sold"
                pending = None

    for day in days:
        trades = fills.get(day, [])
        actual = [(at, q) for at, q, side in trades if side == "sell"]
        if expected_live is not None:
            expected_live += sum(q if side == "buy" else -q for _, q, side in trades)
        if pending:
            at, price, missing = opening(day)
            if missing:
                for when, qty in actual:
                    if when.time() < time(9):
                        real_sale(qty, when)
                if pending:
                    size_pending(datetime.combine(day, time(9), KST))
                    pending.status = "missing"
                    break  # Retrying with the missing tape resumes this same event.
            for when, qty in actual:
                if missing and when.time() < time(9):
                    continue
                if at is None or when.replace(second=0, microsecond=0) <= at:
                    real_sale(qty, when)
            if pending and at is not None:
                size_pending(at)
                partial_episode = pending.sell_pct < 100
                if pending.remaining:
                    pending.filled_at = at
                    pending.qty = pending.remaining
                    pending.price = price
                    pending.status = "filled"
                else:
                    pending.status = "sold" if pending.signal_qty else "skipped"
                gap += pending.qty
                pending.remaining = 0
                pending = None
            for when, qty in actual:
                if at is not None and when.replace(second=0, microsecond=0) > at:
                    real_sale(qty, when)
        else:
            for when, qty in actual:
                real_sale(qty, when)

        if day not in closes:
            continue
        row = closes[day]
        observed_qty = row.position_qty if row else 0
        close_at = datetime.combine(day, time(20), KST)
        if expected_live is not None and expected_live > observed_qty:
            real_sale(expected_live - observed_qty, close_at)
        expected_live = observed_qty
        if row is None or row.position_qty <= 0:
            gap = 0
            partial_episode = False
            if pending:
                pending.status = "sold"
                pending.remaining = 0
                pending = None
            result.shadow_qty = 0
            result.basis = result.mark = result.threshold = None
            result.as_of = day
            continue
        qty = row.position_qty
        gap = min(gap, qty)
        result.as_of = day
        result.shadow_qty = qty - gap
        result.mark = row.value_krw / qty if row.value_krw > 0 else None
        result.basis = row.avg_price_krw if row.avg_price_krw > 0 else None
        result.threshold = result.basis * (1 - loss_pct / 100) if result.basis else None
        if result.mark and result.threshold and result.mark > result.threshold:
            partial_episode = False
        if not partial_episode and not pending and result.mark and result.threshold and result.mark <= result.threshold and result.shadow_qty:
            pending = PaperExit(signal_date=day, basis=result.basis, mark=result.mark, threshold=result.threshold,
                                base_qty=result.shadow_qty, signal_qty=0, remaining=0)
            credited = 0
            size_pending(close_at)
            result.events.append(pending)
    if pending and pending.status == "pending":
        size_pending(moment)
    result.events.reverse()
    return result


def report(db, accounts, symbol, moment):
    config = settings()
    start, pct = config.paper_stop_start, config.paper_stop_loss_pct
    result = PaperStops(start=start, loss_pct=pct, accounts=[])
    if start is None or pct is None or not accounts:
        return result
    local = moment.astimezone(KST)
    today = local.date()
    ids = {a.account_id for a in accounts}
    market_days = set(db.scalars(select(DailyBar.trade_date).where(
        DailyBar.symbol.in_(["069500", symbol]), DailyBar.volume > 0, DailyBar.trade_date.between(start, today))))
    market_days.update(db.scalars(select(MarketDay.day).where(
        MarketDay.is_open.is_(True), MarketDay.day.between(start, today))))
    # Check today's minute tape even before the daily price or calendar has arrived.
    confirmed_days = market_days.copy()
    if today >= start and today.weekday() < 5 and local.time() >= time(9):
        market_days.add(today)
    days = sorted(market_days)
    positions = defaultdict(dict)
    for account_id, day, observed, row in db.execute(
        select(AccountDaily.account_id, AccountDaily.trade_date, AccountDaily.as_of, PositionDaily)
        .outerjoin(PositionDaily, (PositionDaily.account_id == AccountDaily.account_id) &
                   (PositionDaily.trade_date == AccountDaily.trade_date) & (PositionDaily.symbol == symbol))
        .where(AccountDaily.account_id.in_(ids), AccountDaily.trade_date.between(start, today))):
        # The broker's last end-of-day mark can include evening trades. Never use an intraday-only balance.
        observed_local = observed.astimezone(KST)
        if (day in confirmed_days and observed_local.date() == day and observed_local.time() >= time(15, 30)
                and (day < today or local.time() >= time(20))):
            positions[account_id][day] = row

    lower = datetime.combine(start, time.min, KST)
    fills = db.scalars(select(Fill).where(Fill.account_id.in_(ids), Fill.symbol == symbol,
                                          Fill.executed_at.between(lower, moment)).order_by(Fill.executed_at, Fill.fill_id)).all()
    singles = {f.order_id for f in fills if f.granularity == "single" and f.order_id is not None}
    trades = defaultdict(lambda: defaultdict(list))
    for f in fills:
        if f.granularity != "order_total" or f.order_id not in singles:
            at = f.executed_at.astimezone(KST)
            trades[f.account_id][at.date()].append((at, f.qty, f.side))

    @lru_cache(maxsize=2)
    def monthly_tape(year, month):
        first = date(year, month, 1)
        last = min(today, first.replace(day=monthrange(year, month)[1]))
        return {s.day: s for s in bars.load(symbol, first, last)}

    @lru_cache(None)
    def opening(day):
        prior = db.scalar(select(DailyBar.close_krw).where(DailyBar.symbol == symbol, DailyBar.trade_date < day,
                          DailyBar.volume > 0).order_by(DailyBar.trade_date.desc()).limit(1))
        try:
            session = monthly_tape(day.year, day.month).get(day)
        except (httpx.HTTPError, OSError, ValueError):
            return None, None, True
        quote = db.get(DailyBar, (symbol, day))
        if session is not None:
            slots = (session.traded() & (session.volume > 0)).nonzero()[0]
            if len(slots):
                first_price = Decimal(str(session.open[slots[0]]))
                if prior and abs(first_price / prior - 1) > Decimal(".31"):
                    return None, None, True
                if quote and quote.open_krw > 0 and abs(first_price / quote.open_krw - 1) > Decimal(".005"):
                    return None, None, True
            for slot in slots:
                at = datetime.combine(day, time(9), KST) + timedelta(minutes=int(slot))
                if at > local:
                    break
                price = Decimal(str(session.open[slot]))
                if price > 0 and not (prior and session.high[slot] == session.low[slot] and price < prior * Decimal(".72")):
                    return at, price, False
        no_trades = session is None or not (session.traded() & (session.volume > 0)).any()
        missing = no_trades and ((quote is not None and quote.volume > 0) or
                                 (quote is None and day < today and day in confirmed_days))
        return None, None, missing

    ratios = defaultdict(list)
    for setting in db.scalars(select(PaperStopRatio).where(PaperStopRatio.account_id.in_(ids),
            PaperStopRatio.symbol == symbol, PaperStopRatio.effective_at <= moment).order_by(PaperStopRatio.effective_at)):
        ratios[setting.account_id].append(setting)
    # Newly bought holdings can be configured before their first settled close.
    latest_snapshot = (select(AccountSnapshot.snapshot_id)
                       .where(AccountSnapshot.account_id == Account.account_id, AccountSnapshot.as_of <= moment)
                       .order_by(AccountSnapshot.as_of.desc()).limit(1).scalar_subquery())
    held = set(db.scalars(select(Account.account_id).join(PositionSnapshot, PositionSnapshot.snapshot_id == latest_snapshot)
                         .where(Account.account_id.in_(ids), PositionSnapshot.symbol == symbol, PositionSnapshot.position_qty > 0)))
    for account in accounts:
        account_rows = positions[account.account_id]
        if account.account_id in held or any(r is not None for r in account_rows.values()):
            result.accounts.append(replay(account, days, account_rows, trades[account.account_id], opening, pct,
                                          ratios[account.account_id], moment))
    return result
