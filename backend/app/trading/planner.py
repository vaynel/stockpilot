"""Makes the trade plans of the day from the assignments.

An assignment says: this strategy version may trade the stocks of this watch group in this account, with this budget.
Each trading day it gets one waiting plan per stock. The watcher then waits for the entry signal of each plan.

The planner is called every round and makes only what is missing, so a stock added to the group at noon gets its plan
a minute later, and a restart makes nothing twice.
"""
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth import now
from ..backtest import service
from ..brokers import BrokerError
from ..brokers.base import KST
from ..market import bars, feed, investors
from ..market.bars import slot_of
from ..models import AccountTradingSetting, MarketDay, Stock, Strategy, StrategyAssignment, StrategyVersion, TradePlan, WatchGroup
from ..strategy import supply_breakout as sb
from . import executor

# An assignment watches this many stocks at most: every waiting plan costs a quote call a minute.
GROUP_LIMIT = 30


def market_open(db: Session, day: date) -> bool:
    """Whether the market opens on `day`. The broker's calendar is read once a day. Without it, a weekday counts as open."""
    known = db.get(MarketDay, day)
    if known:
        return known.is_open
    quotes = feed.quote_api(db)
    if quotes:
        try:
            listed = quotes[0].trading_days(quotes[1], day)
        except BrokerError:
            listed = {}
        for each, is_open in listed.items():
            db.execute(insert(MarketDay).values(day=each, is_open=is_open).on_conflict_do_update(index_elements=["day"], set_={"is_open": is_open, "checked_at": now()}))
        db.commit()
        if day in listed:
            return listed[day]
    return day.weekday() < 5


def restricted(stock: Stock | None) -> bool:
    return bool(stock and (stock.trading_status != "normal" or stock.is_managed or stock.caution == "정리매매"))


def plan_day(db: Session, moment: datetime, history) -> dict[str, int]:
    """Makes the missing plans of today. `history(symbol)` gives the daily bars before today, for the stop distances.

    Nothing is made on a closed day, after a strategy's last entry time, for an account that is switched off, or while
    everything is halted: a plan made then would only wait and expire.
    """
    local = moment.astimezone(KST)
    count = {"made": 0, "assignments": 0}
    if executor.control(db).halted or not market_open(db, local.date()):
        return count
    minute = slot_of(local.strftime("%H%M"))
    for assignment in db.scalars(select(StrategyAssignment).where(StrategyAssignment.enabled).order_by(StrategyAssignment.assignment_id)):
        setting = db.get(AccountTradingSetting, assignment.account_id)
        version = db.get(StrategyVersion, assignment.version_id)
        group = db.get(WatchGroup, assignment.watch_group_id) if assignment.watch_group_id else None
        # A version that lost its pass after it was assigned makes no new plans. Plans already open run to their end.
        if not (setting and setting.auto_enabled) or version.status != "passed" or not group or executor.open_stop(db, assignment.account_id):
            continue
        module = service.STRATEGIES[db.get(Strategy, version.strategy_id).key]
        params = module.Params(**version.params)
        if minute > slot_of(params.entry_until):
            continue
        # A strategy with `market_ok` makes no plan on a day the market does not allow, as its backtest did.
        if hasattr(module, "market_ok") and module.market_days(params) and not module.market_ok(history(module.MARKET_SYMBOL), params):
            continue
        count["assignments"] += 1
        have = set(db.scalars(select(TradePlan.symbol).where(TradePlan.assignment_id == assignment.assignment_id, TradePlan.trade_date == local.date())))
        # A swing plan of an earlier day may still hold the stock. The account gets no second plan for it until that one ends.
        have |= set(db.scalars(select(TradePlan.symbol).where(TradePlan.account_id == assignment.account_id, TradePlan.state.in_(executor.OPEN_STATES))))
        for item in sorted(group.items, key=lambda i: (i.sort_order, i.symbol))[:GROUP_LIMIT]:
            if item.symbol in have or restricted(db.get(Stock, item.symbol)):
                continue
            past = history(item.symbol)
            # A strategy with `eligible` trades a stock only when its earlier days allow it, such as after foreigners bought.
            if hasattr(module, "eligible"):
                known = investors.flows(db, item.symbol)
                if not module.eligible([known.get(d.day) for d in past[-module.flow_days(params):]], params):
                    continue
            if any(bars.breaks(past)[-module.history_days(params):]):
                continue  # A split or a change of price basis in the days the rules read: its fall or rise is not real.
            atr = sb.atr_pct(past, params.atr_days)
            if atr is None:
                continue  # Too little history to size a stop.
            plan = TradePlan(account_id=assignment.account_id, assignment_id=assignment.assignment_id, version_id=version.version_id, trade_date=local.date(), symbol=item.symbol,
                             name=item.name, budget_krw=assignment.budget_krw, stop_pct=round(sb.stop_pct(atr, params), 3), trail_pct=round(sb.trail_pct(atr, params), 3), exit_time=params.exit_time,
                             hold_days=params.hold_days)
            db.add(plan)
            db.flush()
            executor.event(db, plan, "created", by="assignment", atr_pct=round(atr, 3))
            count["made"] += 1
        db.commit()
    return count


def sessions_since(db: Session, start: date, end: date) -> int:
    """Trading days after `start` up to and including `end`. A day the calendar does not know counts when it is a weekday."""
    known = dict(db.execute(select(MarketDay.day, MarketDay.is_open).where(MarketDay.day > start, MarketDay.day <= end)).all())
    count, day = 0, start + timedelta(days=1)
    while day <= end:
        count += known.get(day, day.weekday() < 5)
        day += timedelta(days=1)
    return count


def close_stale(db: Session, moment: datetime) -> int:
    """Waiting plans of earlier days never entered. They are closed so that only today's plans are open."""
    today = moment.astimezone(KST).date()
    stale = db.scalars(select(TradePlan).where(TradePlan.state == "waiting", TradePlan.trade_date < today)).all()
    for plan in stale:
        executor.close(db, plan, "expired")
    db.commit()
    return len(stale)


def day_before(day: date) -> date:
    return day - timedelta(days=1)
