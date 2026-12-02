"""The process that watches open trade plans once a minute and collects minute bars.

Each round it reads the newest bars, brings the plans in step with the broker, and moves each plan on by the last
finished minute: a waiting plan may enter, a holding plan may leave by its stop, its trail or the closing time, and an
order that waited too long is withdrawn. Every order goes through the executor, so the halt and the switches of the
accounts decide whether anything is really sent.

    ./run.sh python -m app.trading.watcher            # runs until stopped (systemd: stockpilot-trader)
    ./run.sh python -m app.trading.watcher --once     # one round, then exits
"""
import argparse
import time as clock
from datetime import datetime, time, timedelta

import httpx
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import notify
from ..auth import now
from ..backtest import service
from ..brokers import BrokerError
from ..brokers.base import KST
from ..config import settings
from ..db import session_factory
from ..market import bars, feed, supply
from ..market.bars import SLOTS, DayBars, slot_of
from ..models import Account, AccountTradingSetting, OrderIntent, Strategy, StrategyVersion, TradePlan
from ..strategy import common as sb
from . import executor, planner, sizing
from .ticks import floor_price

# The watcher works from just before the open to just after the close. The collector covers the rest of the day.
FIRST, LAST = time(8, 55), time(15, 40)
# An entry order that has not fully filled after this long is withdrawn. The plan keeps what filled.
ENTRY_WAIT = timedelta(seconds=120)
# An exit order that has not fully filled after this long is withdrawn and priced again.
EXIT_WAIT = timedelta(seconds=60)
# A sell limit this far under the last price fills at the best bid at once, and can not fall through a gap without end.
EXIT_DISCOUNT = 0.02
# Stocks of watch groups without an open plan are read this often. One read brings 30 minutes of bars.
BACKGROUND_EVERY = timedelta(minutes=10)
# Calendar days of daily bars read before today. A rule reads at most 121 trading days (periods of 120 days and the day
# before), and the backtest reads twice that in calendar days plus two weeks. Fewer would leave a 120-day high unknown.
HISTORY_CALENDAR_DAYS = 260
ACTIVE_INTENTS = ("created", "held", "sending", "unknown", "accepted")


class Feed:
    """Minute bars for the watcher: today's from the broker, kept in memory, and earlier days from Elasticsearch."""

    def __init__(self, db: Session):
        self.db = db
        self.today: dict[str, dict[str, tuple]] = {}
        self.day = None
        self.past: dict[str, list[DayBars]] = {}
        self.background_at = None
        # Today's candidates of the wide assignments, kept by the planner.
        self.chosen: dict = {}

    def refresh(self, symbols: list[str], moment: datetime, full: set[str] = frozenset()) -> None:
        """Reads the newest bars of the symbols and stores them. A symbol in `full` is read from the open, once."""
        local = moment.astimezone(KST)
        if self.day != local.date():
            self.day, self.today, self.past, self.chosen = local.date(), {}, {}, {}
        pool = feed.Quotes(self.db, "minute_bars") if symbols else None
        if not pool:
            return
        clock_text = local.strftime("%H%M%S")
        fresh: dict[str, list] = {}
        for symbol in symbols:
            whole = symbol in full and symbol not in self.today
            try:
                # Each stock goes to the next account, so the calls are shared between the brokers.
                rows = pool.call(lambda api, token: feed.day_of(api, token, symbol, self.day, clock_text) if whole else api.minute_bars(token, symbol, clock_text))
            except BrokerError:
                continue
            rows = [r for r in rows if r[0] == self.day.strftime("%Y%m%d")]
            self.today.setdefault(symbol, {}).update({r[1]: r for r in rows})
            fresh[symbol] = rows
        try:
            feed.store(fresh)
        except (httpx.HTTPError, RuntimeError):
            # The plans work from memory. Bars that could not be stored are read again by a later backfill.
            pass

    def prices(self, symbols: list[str]) -> dict[str, dict]:
        """The running day of many stocks in a few calls. Empty when no broker can be read: nothing is planned then."""
        try:
            return feed.prices(self.db, symbols)
        except BrokerError:
            return {}

    def bars_of(self, symbol: str) -> DayBars | None:
        rows = self.today.get(symbol)
        if not rows:
            return None
        prices, volume = np.full((4, SLOTS), np.nan), np.zeros(SLOTS)
        for clock_text, row in rows.items():
            slot = slot_of(clock_text)
            if 0 <= slot < SLOTS:
                prices[:, slot], volume[slot] = row[2:6], row[6]
        return DayBars(self.day, prices[0], prices[1], prices[2], prices[3], volume)

    def history(self, symbol: str) -> list[DayBars]:
        if symbol not in self.past:
            with httpx.Client(base_url=settings().elasticsearch_url, timeout=60) as client:
                self.past[symbol] = bars.load(symbol, self.day - timedelta(days=HISTORY_CALENDAR_DAYS), self.day - timedelta(days=1), client)
        return self.past[symbol]


def confirmed(day: DayBars, last: int) -> DayBars:
    """The day as it was known when minute `last` had finished: later minutes are blank."""
    cut = lambda series, blank: np.concatenate((series[: last + 1], np.full(SLOTS - last - 1, blank)))  # noqa: E731
    return DayBars(day.day, cut(day.open, np.nan), cut(day.high, np.nan), cut(day.low, np.nan), cut(day.close, np.nan), cut(day.volume, 0.0))


def has_active(db: Session, plan: TradePlan, purpose: str) -> OrderIntent | None:
    return db.scalar(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == purpose, OrderIntent.status.in_(ACTIVE_INTENTS)).limit(1))


def advance(db: Session, plan: TradePlan, feed_: Feed, moment: datetime) -> None:
    """Moves one plan on by the last finished minute. Call it after the account's fills are applied."""
    local = moment.astimezone(KST)
    last = slot_of(local.strftime("%H%M")) - 1
    day = feed_.bars_of(plan.symbol)
    closing = slot_of(plan.exit_time)
    if plan.state == "waiting":
        _maybe_enter(db, plan, feed_, day, last, closing)
    elif plan.state == "entering":
        intent = has_active(db, plan, "entry")
        if intent and intent.status == "accepted" and intent.sent_at and moment - intent.sent_at > ENTRY_WAIT and not intent.cancel_requested_at:
            executor.cancel(db, intent)
    elif plan.state == "holding" and plan.held_qty > 0:
        # A swing plan is kept until its last day. Before that only its stops can sell it.
        last_day = planner.sessions_since(db, plan.trade_date, local.date()) >= plan.hold_days
        _maybe_exit(db, plan, day, last, closing if last_day else SLOTS + 1)
    elif plan.state == "exiting":
        intent = has_active(db, plan, "exit")
        if intent and intent.status == "accepted" and intent.sent_at and moment - intent.sent_at > EXIT_WAIT and not intent.cancel_requested_at:
            executor.cancel(db, intent)
    db.commit()


def _maybe_enter(db: Session, plan: TradePlan, feed_: Feed, day: DayBars | None, last: int, closing: int) -> None:
    if not plan.version_id or has_active(db, plan, "entry"):
        return  # A plan made by hand sent its entry when it was made.
    version = db.get(StrategyVersion, plan.version_id)
    key = db.get(Strategy, version.strategy_id).key
    if not service.STRATEGIES.has(key):
        return  # Its rules are not on this server: no entry. Exits read the plan itself and go on.
    module = service.STRATEGIES[key]
    params = module.Params(**version.params)
    if last > slot_of(params.entry_until) or last >= closing:
        executor.close(db, plan, "expired")
        return
    if day is None or last < 0 or np.isnan(day.close[last]):
        return
    signal = module.find_entry(confirmed(day, last), feed_.history(plan.symbol), params)
    # Only a signal of the minute just finished, or the one before if a round was late. An older one has passed.
    if not signal or last - signal[0] > 1:
        return
    line = signal[1]
    limit = line * (1 + params.chase_pct / 100)
    price = float(day.close[last])
    plan.line_price_krw, plan.chase_limit_krw = line, floor_price(limit)
    if price > limit:
        executor.event(db, plan, "signal_skipped", reason="chase", price=price, limit=floor_price(limit))
        executor.close(db, plan, "chase")
        return
    setting = db.get(AccountTradingSetting, plan.account_id)
    stop_price = price * (1 - float(plan.stop_pct) / 100)
    qty = sb.quantity(float(plan.budget_krw), price, stop_price, float(sizing.max_order(db, setting)) if setting else 0.0, float(plan.budget_krw), params)
    if qty <= 0:
        executor.event(db, plan, "signal_skipped", reason="size", price=price)
        executor.close(db, plan, "size")
        return
    # A buy limit a little above the last price fills at the ask, and never above the chase limit.
    intent = executor.new_intent(db, plan, "entry", qty, floor_price(min(limit, price * 1.005)), expected_price=price)
    executor.event(db, plan, "signal", minute=bars.clock_of(signal[0]), line=line, price=price, qty=qty)
    db.commit()
    executor.send(db, intent.intent_id)


def _maybe_exit(db: Session, plan: TradePlan, day: DayBars | None, last: int, closing: int) -> None:
    if has_active(db, plan, "exit"):
        return
    # `known` is the price the decision saw. Without a bar the order is priced off the entry price, which nobody saw trade.
    reason, price, known = None, float(plan.avg_entry_krw), None
    if day is not None and last >= 0 and not np.isnan(day.close[last]):
        price = known = float(day.close[last])
        highest = float(plan.highest_krw or plan.avg_entry_krw)
        if day.low[last] <= float(plan.avg_entry_krw) * (1 - float(plan.stop_pct) / 100):
            reason = "stop"
        elif day.low[last] <= highest * (1 - float(plan.trail_pct) / 100):
            reason = "trail"
        plan.highest_krw = max(highest, float(day.high[last]))
    if last + 1 >= closing:
        reason = "time"
    if not reason:
        return
    intent = executor.new_intent(db, plan, "exit", plan.held_qty, floor_price(price * (1 - EXIT_DISCOUNT)), reason=reason, expected_price=known)
    executor.event(db, plan, "exit_signal", reason=reason, price=price)
    db.commit()
    executor.send(db, intent.intent_id)


def round_(db: Session, feed_: Feed, moment: datetime) -> dict[str, int]:
    """One round: bars, the broker, then every open plan."""
    local = moment.astimezone(KST)
    if feed_.day != local.date():
        feed_.day, feed_.today, feed_.past, feed_.chosen = local.date(), {}, {}, {}
    planner.close_stale(db, moment)
    made = planner.plan_day(db, moment, feed_.history)
    plans = db.scalars(select(TradePlan).where(TradePlan.state.in_(executor.OPEN_STATES)).order_by(TradePlan.plan_id)).all()
    symbols = sorted({p.symbol for p in plans})
    feed_.refresh(symbols, moment, full=set(symbols))
    for account in db.scalars(select(Account).where(Account.account_id.in_({p.account_id for p in plans} or {0}))):
        executor.settle(db, account)
    for plan in plans:
        db.refresh(plan)
        advance(db, plan, feed_, moment)
    executor.control(db).watcher_seen_at = moment
    db.commit()
    try:
        notify.deliver(db)
    except Exception:  # noqa: BLE001  a message that can not be sent must not stop the round
        db.rollback()
    # The wide assignments read hundreds of prices, so they come after the open plans. Their new plans are watched
    # from the next round on.
    try:
        wide = planner.plan_wide(db, moment, feed_.history, feed_.prices, feed_.chosen)
    except Exception:  # noqa: BLE001  a failed reading of candidates must not end the round of the open plans
        db.rollback()
        wide = {"made": 0, "candidates": 0, "not_ready": 0}
    # Readings that feed later research come after the plans: they must not delay a stop.
    if planner.market_open(db, local.date()):
        try:
            supply.collect_due(db, moment)
        except Exception:  # noqa: BLE001  a missed reading is a gap in research data, not a reason to stop watching
            db.rollback()
    # The other stocks of the watch groups come last: about half a minute of reading must not delay a stop.
    if not feed_.background_at or moment - feed_.background_at >= BACKGROUND_EVERY:
        feed_.refresh([s for s in feed.watch_symbols(db) if s not in symbols], moment)
        feed_.background_at = moment
    return {"plans": len(plans), "symbols": len(symbols), "made": made["made"] + wide["made"], "candidates": wide["candidates"]}


def open_at(moment: datetime) -> bool:
    local = moment.astimezone(KST)
    return local.weekday() < 5 and FIRST <= local.time() <= LAST


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="one round, then exit")
    once = parser.parse_args().once
    with session_factory()() as db:
        feed_ = Feed(db)
        while True:
            moment = now()
            if once or open_at(moment):
                try:
                    print("round", round_(db, feed_, moment), flush=True)
                except Exception as error:  # noqa: BLE001  one bad round must not end the watch over open positions
                    db.rollback()
                    print("round failed", type(error).__name__, str(error)[:200], flush=True)
            if once:
                return
            # The next round starts a few seconds into the next minute, when its last bar has settled.
            clock.sleep(max(1.0, 63 - datetime.now().second))


if __name__ == "__main__":
    main()
