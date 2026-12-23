"""Read prices, confirmed buys and sells, whole trades, and current strategy exits for one stock."""
from datetime import date, datetime, time, timedelta
from inspect import Parameter, signature

from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import now
from .brokers.base import KST
from .models import DailyBar, Fill, MarketDailyBar, Strategy, StrategyVersion, TradePlan
from .strategy import common


def fills_of(db: Session, symbol: str, account_ids, start: date | None = None, end: date | None = None) -> list[Fill]:
    """The fills of one stock, oldest first. An order read fill by fill may also have a row for its total: that row is left out."""
    query = select(Fill).where(Fill.symbol == symbol, Fill.account_id.in_(account_ids), Fill.qty > 0, Fill.price_krw > 0)
    if start:
        query = query.where(Fill.executed_at >= datetime.combine(start, time.min, KST))
    if end:
        query = query.where(Fill.executed_at < datetime.combine(end + timedelta(days=1), time.min, KST))
    fills = db.scalars(query.order_by(Fill.executed_at, Fill.fill_id)).all()
    singles = {f.order_id for f in fills if f.granularity == "single" and f.order_id is not None}
    return [f for f in fills if f.granularity != "order_total" or f.order_id not in singles]


def trades_of(fills: list[Fill], day: date) -> tuple[list[Fill], bool, bool]:
    """Every fill of the trades that were bought or sold on a day, account by account.

    A trade runs from holding none to holding none again. Also says whether one of them is still held, and whether more was
    sold than bought, which happens to shares bought before the account was connected."""
    found: list[Fill] = []
    still_held = unbought = False
    for account in dict.fromkeys(f.account_id for f in fills):
        held, rows = 0, []
        trades = []
        for fill in (f for f in fills if f.account_id == account):
            rows.append(fill)
            held += fill.qty if fill.side == "buy" else -fill.qty
            if held <= 0:
                trades.append((rows, False, held < 0))
                held, rows = 0, []
        if rows:
            trades.append((rows, True, False))
        for rows, is_open, short in trades:
            if any(f.executed_at.astimezone(KST).date() == day for f in rows):
                found += rows
                still_held, unbought = still_held or is_open, unbought or short
    return sorted(found, key=lambda f: (f.executed_at, f.fill_id)), still_held, unbought


def closes(db: Session, symbol: str, start: date, end: date) -> list[tuple[date, float]]:
    """Daily closes between two days. A stock whose minute bars are not collected takes them from market_daily_bars."""
    found: dict[date, float] = {}
    for table in (MarketDailyBar, DailyBar):
        rows = db.execute(select(table.trade_date, table.close_krw).where(
            table.symbol == symbol, table.trade_date.between(start, end), table.close_krw > 0))
        found.update({day: float(close) for day, close in rows})
    return sorted(found.items())


def exit_lines(db: Session, symbol, aliases):
    plans = db.execute(select(TradePlan, StrategyVersion.params, Strategy.name)
                       .join(StrategyVersion, StrategyVersion.version_id == TradePlan.version_id)
                       .join(Strategy, Strategy.strategy_id == StrategyVersion.strategy_id)
                       .where(TradePlan.account_id.in_(aliases), TradePlan.symbol == symbol, TradePlan.state == "holding",
                              TradePlan.held_qty > 0, TradePlan.avg_entry_krw > 0).order_by(TradePlan.account_id, TradePlan.plan_id))
    result = []
    # Some installed watcher versions offer their own parameterized exit calculator.
    calculator = getattr(common, "exit_stop_level", None)
    optional = [k for k, p in signature(calculator).parameters.items() if p.default is not Parameter.empty] if calculator else []
    for plan, params, name in plans:
        entry = float(plan.avg_entry_krw)
        peak = float(plan.highest_krw or entry)
        stop, trail = float(plan.stop_pct), float(plan.trail_pct)
        if calculator:
            price, reason = calculator(entry, peak, stop, trail, **{k: float(params[k]) for k in optional if (params or {}).get(k) is not None})
        else:
            fixed, trailing = entry * (1 - stop / 100), peak * (1 - trail / 100)
            price, reason = (trailing, "trail") if trailing > fixed else (fixed, "stop")
        if price > 0:
            result.append({"id": str(plan.plan_id), "account": aliases[plan.account_id], "strategy": name, "reason": reason,
                           "price": round(price, 6), "qty": plan.held_qty})
    # Include active holding profit-guard plans (version_id is None, profit_guard is set).
    guards = db.scalars(select(TradePlan).where(
        TradePlan.account_id.in_(aliases), TradePlan.symbol == symbol, TradePlan.state == "holding",
        TradePlan.held_qty > 0, TradePlan.avg_entry_krw > 0, TradePlan.profit_guard.is_not(None),
    ).order_by(TradePlan.account_id, TradePlan.plan_id)).all()
    for plan in guards:
        entry = float(plan.avg_entry_krw)
        peak = float(plan.highest_krw or entry)
        floor_krw, _, _, _ = common.profit_guard_levels(entry, peak, plan.profit_guard)
        fixed = entry * (1 - float(plan.stop_pct) / 100) if float(plan.stop_pct or 0) > 0 else 0.0
        if floor_krw is not None and floor_krw >= fixed:
            price, reason = floor_krw, "trail"
        elif fixed > 0:
            price, reason = fixed, "stop"
        else:
            continue
        result.append({"id": str(plan.plan_id), "account": aliases[plan.account_id], "strategy": "계단식 수익 보전",
                       "reason": reason, "price": round(price, 6), "qty": plan.held_qty})
    return result


def annotations(db: Session, symbol, accounts, start, end, first_day, days):
    aliases = {account.account_id: account.account_alias for account in accounts}
    marks: dict[str, list[dict]] = {"buy": [], "sell": []}
    for f in fills_of(db, symbol, aliases, start, end):
        marks[f.side].append({"id": str(f.fill_id), "date": f.executed_at.astimezone(KST).date(), "at": f.executed_at, "account": aliases[f.account_id],
                              "qty": f.qty, "price": f.price_krw, "amount": f.amount_krw, "granularity": f.granularity})
    buys = marks["buy"]
    today = now().astimezone(KST).date()
    until = min(end or today, today)
    # A recently bought holding still has a market price history before the purchase.
    since = start or min(d for d in (until - timedelta(days=91), first_day, buys[0]["date"] if buys else None) if d)
    prices = {d: {"date": d, "close": price, "source": "balance"} for d, _, _, _, price, _ in days if price and price > 0}
    daily = select(DailyBar.trade_date, DailyBar.close_krw).where(
        DailyBar.symbol == symbol, DailyBar.trade_date.between(since, until), DailyBar.close_krw > 0)
    for day, close in db.execute(daily):
        prices[day] = {"date": day, "close": close, "source": "daily"}
    return {"buys": buys, "sells": marks["sell"], "prices": [prices[d] for d in sorted(prices)],
            "sell_lines": exit_lines(db, symbol, aliases) if end is None or end >= today else []}
