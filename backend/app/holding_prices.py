"""Read prices, confirmed buys and sells, whole trades, and current strategy exits for one stock."""
from datetime import date, timedelta
from decimal import Decimal
from inspect import Parameter, signature

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import sync
from .auth import now
from .brokers.base import KST
from .models import DailyBar, Fill, MarketDailyBar, RealizedMatch, Strategy, StrategyVersion, TradePlan
from .strategy import common


def fills_of(db: Session, symbol: str, account_ids) -> list[Fill]:
    """The fills of one stock, oldest first. An order read fill by fill may also have a row for its total: that row is left out."""
    query = select(Fill).where(Fill.symbol == symbol, Fill.account_id.in_(account_ids), Fill.qty > 0, Fill.price_krw > 0)
    fills = db.scalars(query.order_by(Fill.executed_at, Fill.fill_id)).all()
    singles = {f.order_id for f in fills if f.granularity == "single" and f.order_id is not None}
    return [f for f in fills if f.granularity != "order_total" or f.order_id not in singles]


def day_of(fill: Fill) -> date:
    return fill.executed_at.astimezone(KST).date()


def split_trades(fills: list[Fill]) -> list[tuple[list[Fill], bool, bool]]:
    """The fills of one stock cut into trades, account by account. A trade runs from holding none to holding none again.

    Each comes with whether it is still held, and whether more was sold than bought, which happens to shares bought before
    the account was connected."""
    trades = []
    for account in dict.fromkeys(f.account_id for f in fills):
        held, rows = 0, []
        for fill in (f for f in fills if f.account_id == account):
            rows.append(fill)
            held += fill.qty if fill.side == "buy" else -fill.qty
            if held <= 0:
                trades.append((rows, False, held < 0))
                held, rows = 0, []
        if rows:
            trades.append((rows, True, False))
    return trades


def trades_of(fills: list[Fill], day: date) -> tuple[list[Fill], bool, bool]:
    """Every fill of the trades that were bought or sold on a day, whether one is still held, and whether a buy is missing."""
    mine = [trade for trade in split_trades(fills) if any(day_of(f) == day for f in trade[0])]
    found = sorted((f for rows, _, _ in mine for f in rows), key=lambda f: (f.executed_at, f.fill_id))
    return found, any(is_open for _, is_open, _ in mine), any(short for _, _, short in mine)


def realized_of(db: Session, symbol: str, chosen: list, every: list) -> tuple[Decimal, Decimal, bool, int] | None:
    """What the sales of some trades earned, what those shares had cost, whether fees and taxes are taken off, and how
    many sold shares are left out because no record says what they earned.

    The broker reports profit per day, not per trade. A day whose sales belong to a trade outside `chosen` can not be split,
    and a sale of today may not be reported yet. A finished trade is then counted from its own fills, before costs."""
    def sales(trades):
        return [f for rows, _, _ in trades for f in rows if f.side == "sell"]

    ours = sales(chosen)
    if not ours:
        return Decimal(0), Decimal(0), True, 0
    mine = {f.fill_id for f in ours}
    orders = {f.order_id for f in ours if f.order_id is not None}
    days = {(f.account_id, day_of(f)) for f in ours}
    shared = days & {(f.account_id, day_of(f)) for f in sales(every) if f.fill_id not in mine}
    matches = db.scalars(select(RealizedMatch).where(RealizedMatch.symbol == symbol, RealizedMatch.account_id.in_({f.account_id for f in ours}))).all()
    split = True
    picked = []
    for m in matches:
        key = (m.account_id, m.exit_at.astimezone(KST).date())
        if m.exit_order_id is not None:
            if m.exit_order_id in orders:
                picked.append(m)
        elif key in days:
            split = split and key not in shared
            picked.append(m)
    left_out = sum(f.qty for f in ours) - sum(m.qty for m in picked)
    if split and (left_out == 0 or (left_out > 0 and picked and any(is_open or short for _, is_open, short in chosen))):
        return sum((m.net_pnl_krw for m in picked), Decimal(0)), sum((m.entry_price_krw * m.qty for m in picked), Decimal(0)), True, left_out
    if any(is_open or short for _, is_open, short in chosen):
        return None
    bought = sum((f.amount_krw for rows, _, _ in chosen for f in rows if f.side == "buy"), Decimal(0))
    return sum((f.amount_krw for f in ours), Decimal(0)) - bought, bought, False, 0


def profit_of(db: Session, symbol: str, chosen: list, every: list, holders) -> dict:
    """What trades earned in won: the sales so far and the shares still held by the accounts of `holders`.

    A part that is not known is null, and then so is the total."""
    whole = realized_of(db, symbol, chosen, every)
    each = [whole] if whole and not whole[3] else [realized_of(db, symbol, [trade], every) for trade in chosen]
    parts = [p for p in each if p]
    known = bool(parts) or not chosen
    realized, cost = (sum((p[i] for p in parts), Decimal(0)) for i in (0, 1)) if known else (None, None)
    left_out = sum(p[3] for p in parts)
    if len(each) == len(chosen):
        left_out += sum(f.qty for (rows, _, _), p in zip(chosen, each) if not p for f in rows if f.side == "sell")
    held = [p for account in holders if account.credential and (balance := sync.latest_snapshot(db, account.account_id))
            for p in balance.positions if p.symbol == symbol and p.position_qty]
    valuation = sum((p.valuation_pnl_krw for p in held), Decimal(0)) if held else None
    missing = not known or (valuation is None and any(is_open for _, is_open, _ in chosen))
    total = None if missing else realized + (valuation or 0)
    paid = None if missing else cost + sum((p.value_krw - p.valuation_pnl_krw for p in held), Decimal(0))
    sold = any(f.side == "sell" for rows, _, _ in chosen for f in rows)
    return {"total_krw": total, "return_pct": round(float(total / paid) * 100, 2) if paid else None, "realized_krw": realized if sold else None,
            "valuation_krw": valuation, "after_costs": known and all(p[2] for p in parts), "left_out_qty": left_out}


def held_trades(fills: list[Fill]) -> list:
    """The trades held now, or else the last one that was sold."""
    trades = [trade for trade in split_trades(fills) if not trade[2]]
    now_held = [trade for trade in trades if trade[1]]
    return now_held or sorted(trades, key=lambda trade: trade[0][-1].executed_at)[-1:]


def held_period(fills: list[Fill]) -> dict | None:
    """From when to when the stock was held: the trades held now, or else the last one.

    `first_price` is the first buy, and `last_price` the last sale. `until` and `last_price` are null while it is held."""
    trades = held_trades(fills)
    if not trades:
        return None
    now_held = trades[0][1]
    rows = sorted((f for trade, _, _ in trades for f in trade), key=lambda f: f.executed_at)
    return {"since": day_of(rows[0]), "until": None if now_held else day_of(rows[-1]),
            "first_price": rows[0].price_krw, "last_price": None if now_held else rows[-1].price_krw}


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
    every = fills_of(db, symbol, aliases)
    for f in every:
        if (start and day_of(f) < start) or (end and day_of(f) > end):
            continue
        marks[f.side].append({"id": str(f.fill_id), "date": day_of(f), "at": f.executed_at, "account": aliases[f.account_id],
                              "qty": f.qty, "price": f.price_krw, "amount": f.amount_krw, "granularity": f.granularity})
    buys = marks["buy"]
    today = now().astimezone(KST).date()
    until = min(end or today, today)
    # A holding shows where its price came from too: a month and a half before the first day there is a record of.
    since = start or min(d for d in (until - timedelta(days=91), first_day, buys[0]["date"] if buys else None) if d) - timedelta(days=45)
    prices = {d: {"date": d, "close": price, "source": "balance"} for d, _, _, _, price, _ in days if price and price > 0}
    for day, close in closes(db, symbol, since, until):
        prices[day] = {"date": day, "close": close, "source": "daily"}
    held, trades = held_period(every), split_trades(every)
    if held:
        # The highest and lowest close of the holding, whatever period the chart shows.
        range_ = [{"date": d, "close": c} for d, c in closes(db, symbol, held["since"], held["until"] or today)]
        held["high"] = max(range_, key=lambda p: p["close"], default=None)
        held["low"] = min(range_, key=lambda p: p["close"], default=None)
        mine = held_trades(every)
        openers = {rows[0].account_id for rows, is_open, _ in mine if is_open}
        held["profit"] = profit_of(db, symbol, mine, trades, [a for a in accounts if a.account_id in openers])
    # Every trade of the stock added up, with the shares held now.
    whole = {**profit_of(db, symbol, trades, trades, accounts), "trades": sum(not is_open for _, is_open, _ in trades)}
    return {"held": held, "profit": whole, "buys": buys, "sells": marks["sell"], "prices": [prices[d] for d in sorted(prices)],
            "sell_lines": exit_lines(db, symbol, aliases) if end is None or end >= today else []}
