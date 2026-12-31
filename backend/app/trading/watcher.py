"""The process that watches open trade plans once a minute and collects minute bars.

Each round it reads the newest bars, brings the plans in step with the broker, and moves each plan on by the last
finished minute: a waiting plan may enter, a holding plan may leave by its stop, its trail or the closing time, and an
order that waited too long is withdrawn. Every order goes through the executor, so the halt and the switches of the
accounts decide whether anything is really sent.

    ./run.sh python -m app.trading.watcher            # runs until stopped (systemd: stockpilot-trader)
    ./run.sh python -m app.trading.watcher --once     # one round, then exits
"""
import argparse
import logging
import time as clock
from datetime import datetime, time, timedelta

import httpx
import numpy as np
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .. import notify, sync, wording
from ..auth import now
from ..backtest import service
from ..brokers import BrokerError, latency
from ..brokers.base import KST
from ..config import settings
from ..db import engine, session_factory
from ..market import bars, feed, supply
from ..market.bars import SLOTS, DayBars, slot_of
from ..models import Account, AccountTradingSetting, OrderIntent, Strategy, StrategyVersion, TradePlan
from ..strategy import common as sb
from . import auction, briefing, close_stop, executor, planner, reasons, sizing
from .ticks import floor_price

# The watcher works from just before the opening call auction to just after the close. The collector covers the rest of the day.
FIRST, LAST = time(8, 52), time(15, 40)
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
# Orders leave until the closing auction ends. Later ones would only be refused.
CLOSE = time(15, 30)
# The balance stands in for a missing bar only while it is this fresh.
PRICE_LIFE = timedelta(minutes=3)
log = logging.getLogger(__name__)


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
            except Exception:  # noqa: BLE001  one stock's broken answer must not hide the others
                log.exception("bars of %s were not read", symbol)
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
    return db.scalar(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == purpose, OrderIntent.status.in_(executor.LIVE)).limit(1))


def auto_sell_enabled(db: Session, plan: TradePlan) -> bool:
    return bool(db.scalar(select(Account.auto_sell_enabled).where(Account.account_id == plan.account_id)))


def advance(db: Session, plan: TradePlan, feed_: Feed, moment: datetime) -> None:
    """Moves one plan on by the last finished minute. Call it after the account's fills are applied."""
    with latency.timing() as trace:
        local = moment.astimezone(KST)
        last_close = min(local.replace(second=0, microsecond=0), datetime.combine(local.date(), CLOSE, KST))
        trace.stages["bar_close_age"] = round((local - last_close).total_seconds() * 1000, 3)
        _advance(db, plan, feed_, moment)


def _advance(db: Session, plan: TradePlan, feed_: Feed, moment: datetime) -> None:
    local = moment.astimezone(KST)
    # After the close the last minute of the day stays the last one. A day has no slot for the minutes after it.
    last = min(slot_of(local.strftime("%H%M")) - 1, SLOTS - 1)
    tradable = local.time() < CLOSE
    day = feed_.bars_of(plan.symbol)
    closing = slot_of(plan.exit_time)
    if plan.state == "waiting":
        _maybe_enter(db, plan, feed_, day, last, closing if tradable else 0)
    elif plan.state == "entering":
        intent = has_active(db, plan, "entry")
        if intent and intent.status == "accepted" and intent.sent_at and moment - intent.sent_at > ENTRY_WAIT and not intent.cancel_requested_at:
            # In a call auction no order fills before the match. Taking one back there only loses the sale.
            if not auction.in_call_auction(local.time()):
                executor.cancel(db, intent)
    elif plan.state == "holding" and plan.held_qty > 0:
        # Holding protection plans (`profit_guard`, `close_stop`) stay open across days without a forced time exit.
        # A protection rule laid over a strategy's plan does not take away the strategy's own exits or closing day.
        kept = bool((plan.profit_guard or plan.close_stop) and not plan.version_id)
        last_day = False if kept else planner.sessions_since(db, plan.trade_date, local.date()) >= plan.hold_days
        exit_slot = closing if last_day else SLOTS + 1
        if not last_day and plan.version_id and local.date() > plan.trade_date:
            early = _market_off_exit_slot(db, plan, feed_)
            if early is not None:
                exit_slot = early
        # The opening auction sells a position kept overnight: no stop or time exit stands beside that order. A real-time
        # version waits for the opening auction only. In the closing auction its stop and time exit go out as usual.
        if auction.is_auction_plan(db, plan):
            in_auction = auction.in_call_auction(local.time())
        else:
            in_auction = local.date() > plan.trade_date and auction.in_opening_auction(local.time()) and auction.sells_at_open(db, plan)
        if not in_auction:
            if plan.version_id or plan.profit_guard or not plan.close_stop:
                _maybe_exit(db, plan, day, last, exit_slot, moment, tradable)
        if plan.close_stop and tradable:
            executor._lock(db, plan.account_id)
            db.refresh(plan)
            if plan.state == "holding" and plan.close_stop and not has_active(db, plan, "exit"):
                close_stop.advance(db, plan, day, last, moment, EXIT_DISCOUNT)
        if last_day and not tradable:
            _left_over(db, plan, local)
    elif plan.state == "exiting":
        intent = has_active(db, plan, "exit")
        if intent and intent.status == "accepted" and intent.sent_at and moment - intent.sent_at > EXIT_WAIT and not intent.cancel_requested_at:
            # In a call auction no order fills before the match. Taking one back there only loses the sale.
            if not auction.in_call_auction(local.time()):
                executor.cancel(db, intent)
        if not tradable and not auction.in_call_auction(local.time()) and plan.held_qty > 0:
            _left_over(db, plan, local)  # The broker may not take the order back after the close. The owner is told all the same.
    db.commit()


def _maybe_enter(db: Session, plan: TradePlan, feed_: Feed, day: DayBars | None, last: int, closing: int) -> None:
    if not plan.version_id or has_active(db, plan, "entry"):
        return  # A plan made by hand sent its entry when it was made.
    version = db.get(StrategyVersion, plan.version_id)
    key = db.get(Strategy, version.strategy_id).key
    if not service.STRATEGIES.has(key):
        return  # Its rules are not on this server: no entry. Exits read the plan itself and go on.
    module = service.STRATEGIES[key]
    if getattr(module, "EXECUTION_MODE", "") in ("ws_daytrade", "auction_overnight"):
        return  # Entries are handled by stockpilot-daytrader (WebSocket) or auction.py (call auction); watcher stays as exit fallback.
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
    intent = executor.new_intent(db, plan, "entry", qty, floor_price(min(limit, price * 1.005)), expected_price=price,
                                 why=reasons.for_entry(db, plan, "line", line=line, minute=bars.clock_of(signal[0])))
    if not intent:
        return  # The seat is taken: another order stands for it.
    executor.event(db, plan, "signal", minute=bars.clock_of(signal[0]), line=line, price=price, qty=qty)
    with latency.timing() as trace:
        trace.mark("signal")
        trace.stages["bar_close_age"] = trace.stages.get("bar_close_age", 0) + (last - signal[0]) * 60000
    db.commit()
    executor.send(db, intent.intent_id)


def _market_off_exit_slot(db: Session, plan: TradePlan, feed_: Feed) -> int | None:
    """Returns the open exit slot when a regime-switch strategy turns off or an asset-level `exit_early` triggers."""
    version = db.get(StrategyVersion, plan.version_id)
    if not version:
        return None
    strategy = db.get(Strategy, version.strategy_id)
    if not strategy or not service.STRATEGIES.has(strategy.key):
        return None
    module = service.STRATEGIES[strategy.key]
    params = module.Params(**version.params)
    if getattr(module, "EXIT_ON_MARKET_OFF", False) and hasattr(module, "market_ok") and module.market_days(params):
        if not module.market_ok(feed_.history(module.MARKET_SYMBOL), params):
            return slot_of(params.entry_from)
    if hasattr(module, "exit_early") and module.exit_early(feed_.history(plan.symbol), params):
        return slot_of(params.entry_from)
    return None


def _left_over(db: Session, plan: TradePlan, local: datetime) -> None:
    _warn(db, plan, f"left_over:{local.date()}", "오늘 다 팔지 못했습니다", "장이 끝났는데 주식이 남았습니다. 15:40부터 16:00까지 증권사 앱에서 시간외 종가로 팔 수 있습니다.")


def _warn(db: Session, plan: TradePlan, key: str, title: str, todo: str) -> None:
    """Tells the owner, once for a key, that a held plan is not being protected."""
    account = db.get(Account, plan.account_id)
    executor.tell(db, account, "watcher_stalled", wording.unguarded(plan, account, title, todo), dedupe=f"plan:{plan.plan_id}:{key}")


def _balance_price(db: Session, plan: TradePlan, moment: datetime) -> float | None:
    """The price the broker's balance shows for the stock, while that reading is fresh."""
    snapshot = sync.latest_snapshot(db, plan.account_id)
    if not snapshot or snapshot.as_of < moment - PRICE_LIFE:
        return None
    found = next((p for p in snapshot.positions if p.symbol == plan.symbol), None)
    return float(found.price_krw) if found and found.price_krw else None


def protection_exit(plan: TradePlan, entry: float, highest: float, low: float) -> tuple[str, int, int | None, float] | None:
    """A fixed stop takes precedence when the same price also crosses a guard floor."""
    stop_pct = float(plan.stop_pct or 0)
    fixed_stop = entry * (1 - stop_pct / 100) if stop_pct > 0 else 0.0
    if fixed_stop > 0 and low <= fixed_stop:
        return "stop", plan.held_qty, None, fixed_stop
    if plan.profit_guard:
        hit = sb.profit_guard_signal(entry, highest, low, plan.profit_guard, plan.held_qty)
        if hit:
            return "trail", hit[1], hit[2], hit[0]
    return None


def _maybe_exit(db: Session, plan: TradePlan, day: DayBars | None, last: int, closing: int, moment: datetime, tradable: bool = True) -> None:
    if has_active(db, plan, "exit") or not tradable:
        return
    entry, start = float(plan.avg_entry_krw), None
    be_act, s2_act, s2_trail = 0.0, 0.0, 0.0
    if plan.version_id:
        version = db.get(StrategyVersion, plan.version_id)
        if version and isinstance(version.params, dict):
            be_act = float(version.params.get("be_activate_pct") or 0.0)
            s2_act = float(version.params.get("step2_activate_pct") or 0.0)
            s2_trail = float(version.params.get("step2_trail_pct") or 0.0)
    # Every minute since the last check is looked at, oldest first. The first check of a plan reads the last minute only:
    # the minutes before it may be from before the shares were bought.
    if plan.watched_at:
        seen = plan.watched_at.astimezone(KST)
        start = slot_of(seen.strftime("%H%M")) + 1 if seen.date() == moment.astimezone(KST).date() else 0
    fresh = [s for s in range(last if start is None else start, last + 1) if day is not None and s >= 0 and not np.isnan(day.close[s])]
    # `known` is the price the decision saw. Without one the order is priced off the entry price, which nobody saw trade.
    reason, price, known = None, entry, None
    exit_qty, guard_step = plan.held_qty, None
    # The price line the exit crossed, for the reason the investor reads.
    level = None
    highest = float(plan.highest_krw or entry)
    stop_pct_val = float(plan.stop_pct or 0)
    guard = plan.profit_guard
    # A guard laid over a strategy's plan adds its floors to the strategy's own exits; on a holding alone it is the only rule.
    own_exits = not guard or bool(plan.version_id)
    for slot in fresh:
        hit = protection_exit(plan, entry, highest, float(day.low[slot]))
        if hit:
            if not reason:
                reason, exit_qty, guard_step, level = hit
        elif own_exits:
            stop_lvl, stop_kind = sb.exit_stop_level(entry, highest, stop_pct_val, float(plan.trail_pct), be_act, s2_act, s2_trail)
            if stop_lvl > 0 and day.low[slot] <= stop_lvl and not reason:
                reason, exit_qty, guard_step, level = stop_kind, plan.held_qty, None, stop_lvl
        highest = max(highest, float(day.high[slot]))
    if fresh:
        price = known = float(day.close[fresh[-1]])
        plan.highest_krw = highest
        plan.watched_at = datetime.combine(moment.astimezone(KST).date(), time(9), KST) + timedelta(minutes=fresh[-1])
    elif last >= 0:
        # No bar came. A quiet stock has none, and a failed reading has none either: the balance says what it is worth.
        seen_price = _balance_price(db, plan, moment)
        if seen_price:
            price = known = seen_price
            hit = protection_exit(plan, entry, highest, seen_price)
            if hit:
                reason, exit_qty, guard_step, level = hit
            elif own_exits:
                stop_lvl, stop_kind = sb.exit_stop_level(entry, highest, stop_pct_val, float(plan.trail_pct), be_act, s2_act, s2_trail)
                if stop_lvl > 0 and seen_price <= stop_lvl:
                    reason, level = stop_kind, stop_lvl
            plan.highest_krw = max(highest, seen_price)
        else:
            _warn(db, plan, f"no_price:{moment.astimezone(KST):%Y-%m-%d %H}", "값을 읽지 못하고 있습니다", "손절할 때인지 판단하지 못합니다. 증권사 앱에서 값을 확인하세요.")
    if last + 1 >= closing:
        reason, exit_qty, guard_step, level = "time", plan.held_qty, None, None
    if not reason or not auto_sell_enabled(db, plan):
        return
    # Written before the guard step is marked done: the reason names the step that fired.
    why = reasons.for_exit(db, plan, reason, level=level, guard_step=guard_step)
    intent = executor.new_intent(db, plan, "exit", exit_qty, floor_price(price * (1 - EXIT_DISCOUNT)), reason=reason, expected_price=known, why=why)
    if not intent:
        return
    if guard and guard_step is not None:
        updated = {**guard, "steps": [dict(s) for s in (guard.get("steps") or [])]}
        if guard_step == -1:
            updated["trail_done"] = True
        elif 0 <= guard_step < len(updated["steps"]):
            updated["steps"][guard_step]["done"] = True
        plan.profit_guard = updated
    detail = {"reason": reason, "price": price, "qty": exit_qty, **({"guard_step": guard_step} if guard_step is not None else {})}
    executor.event(db, plan, "exit_signal", **detail)
    with latency.timing() as trace:
        trace.mark("signal")
    db.commit()
    executor.send(db, intent.intent_id)


def _guard(db: Session, what: str, work) -> bool:
    """Runs one piece of a round. A failure is logged and rolled back, and the other pieces go on."""
    try:
        work()
        return True
    except Exception:  # noqa: BLE001  one stock or one account must not end the watch over the others
        db.rollback()
        log.exception("round: %s failed", what)
        return False


def _watch(db: Session, feed_: Feed, moment: datetime, plans: list[TradePlan], failed: list[int]) -> None:
    """Reads the bars of the plans and moves each on by itself. Plans that hold shares come first."""
    plans = sorted(plans, key=lambda p: (p.held_qty <= 0, p.plan_id))
    # Read before any rollback: a plan that failed is looked up again by its number.
    ids = [(p.plan_id, p.symbol) for p in plans]
    symbols = list(dict.fromkeys(symbol for _, symbol in ids))
    _guard(db, "bars", lambda: feed_.refresh(symbols, moment, full=set(symbols)))
    for plan_id, _ in ids:
        def step(plan_id=plan_id):
            plan = db.get(TradePlan, plan_id, populate_existing=True)
            if plan and plan.state in executor.OPEN_STATES:
                advance(db, plan, feed_, moment)

        if not _guard(db, f"plan {plan_id}", step):
            failed.append(plan_id)


def round_(db: Session, feed_: Feed, moment: datetime) -> dict[str, int]:
    """One round: the broker and the open plans first, so that a stop waits for nothing. New plans come after."""
    local = moment.astimezone(KST)
    if feed_.day != local.date():
        feed_.day, feed_.today, feed_.past, feed_.chosen = local.date(), {}, {}, {}
    failed: list[int] = []
    open_market = local.weekday() < 5  # A calendar that can not be read must not stop the watch.
    try:
        open_market = planner.market_open(db, local.date())
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("round: the calendar was not read")
    open_plans = select(TradePlan).where(TradePlan.state.in_(executor.OPEN_STATES)).order_by(TradePlan.plan_id)
    plans = db.scalars(open_plans).all()
    # An account with an order on its way is settled even when its plan was closed: shares may still come.
    busy = set(db.scalars(select(OrderIntent.account_id).where(OrderIntent.status.in_(executor.LIVE))))
    for account in db.scalars(select(Account).where(Account.account_id.in_({p.account_id for p in plans} | busy or {0}))).all():
        _guard(db, f"account {account.account_id}", lambda account=account: executor.settle(db, account, sending=open_market and local.time() < CLOSE))
    plans = db.scalars(open_plans).all()
    done = {p.plan_id for p in plans}
    if open_market:
        _guard(db, "auction open exits", lambda: auction.run_opening_exits(db, moment))
        _watch(db, feed_, moment, plans, failed)
        _guard(db, "auction close entries", lambda: auction.run_closing_entries(db, feed_, moment))
    _guard(db, "stale plans", lambda: planner.close_stale(db, moment))
    made = {"made": 0}
    _guard(db, "plans of the day", lambda: made.update(planner.plan_day(db, moment, feed_.history)))
    new = [p for p in db.scalars(open_plans).all() if p.plan_id not in done]
    if new and open_market:
        _watch(db, feed_, moment, new, failed)
    symbols = sorted({p.symbol for p in plans} | {p.symbol for p in new})
    for plan_id in failed:
        plan = db.get(TradePlan, plan_id)
        if plan and plan.held_qty > 0:
            _warn(db, plan, f"failed:{local:%Y-%m-%d %H}", "자동 매도에 오류가 났습니다", "손절과 매도가 돌지 않을 수 있습니다. 증권사 앱에서 확인하세요.\n서버에서 볼 것: journalctl -u stockpilot-trader")
    executor.control(db).watcher_seen_at = moment
    _guard(db, "daily briefing", lambda: briefing.emit_due(db, moment, open_market))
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
        log.exception("round: wide candidates failed")
        wide = {"made": 0, "candidates": 0, "not_ready": 0}
    # Readings that feed later research come after the plans: they must not delay a stop.
    if open_market:
        try:
            supply.collect_due(db, moment)
        except Exception:  # noqa: BLE001  a missed reading is a gap in research data, not a reason to stop watching
            db.rollback()
    # The other stocks of the watch groups come last: about half a minute of reading must not delay a stop.
    if not feed_.background_at or moment - feed_.background_at >= BACKGROUND_EVERY:
        feed_.refresh([s for s in feed.watch_symbols(db) if s not in symbols], moment)
        feed_.background_at = moment
    return {"plans": len(plans) + len(new), "failed": len(failed), "symbols": len(symbols), "made": made["made"] + wide["made"], "candidates": wide["candidates"]}


def open_at(moment: datetime) -> bool:
    local = moment.astimezone(KST)
    return local.weekday() < 5 and FIRST <= local.time() <= LAST


class Alone:
    """Only one watcher works at a time. A second one waits outside until the first is gone, and trades nothing."""

    def __init__(self):
        self.connection = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._drop()

    def _drop(self) -> None:
        if self.connection is not None:
            try:
                # Cut, not given back to the pool: a pooled connection would keep the lock.
                self.connection.invalidate()
                self.connection.close()
            except SQLAlchemyError:
                pass
            self.connection = None

    def hold(self) -> bool:
        """True while this process holds the lock. A lost connection loses the lock, so it is asked for again."""
        try:
            if self.connection is not None:
                self.connection.execute(select(1))
                self.connection.commit()
                return True
            self.connection = engine().connect()
            taken = self.connection.scalar(select(func.pg_try_advisory_lock(executor.LOCK_SPACE, 0)))
            self.connection.commit()
            if taken:
                return True
            print("another watcher is running: this one does nothing", flush=True)
        except SQLAlchemyError as error:
            print("watcher lock failed", type(error).__name__, flush=True)
        self._drop()
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="one round, then exit")
    once = parser.parse_args().once
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    with session_factory()() as db, Alone() as alone:
        feed_ = Feed(db)
        while True:
            moment = now()
            if (once or open_at(moment)) and alone.hold():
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
