"""A real-time daytrade version kept overnight (hold_days 1): no 15:20 exit, sold in the next session's opening auction.

The order paths run against the fake KIS. The example strategy `example_ws_night` stands in for the private one.
"""
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import select

from app.backtest import engine as bt_engine, service
from app.brokers import latency
from app.market import bars
from app.models import DaytradeConfig, MarketDay, OrderIntent, Strategy, StrategyAssignment, StrategyVersion, TradePlan, WatchGroup, WatchItem
from app.realtime import dispatch, runner
from app.realtime.engine import OrBreakoutEngine, SignalEvent, SymbolBaseline, VwapMomentumEngine, build_engine
from app.realtime.kis_ws import Tick
from app.strategy import example_range, example_ws_night
from app.trading import auction, executor, watcher
from app.trading.ticks import floor_price
from tests.test_backtest import breakout_day, flat_day, history
from tests.test_trading import KST, MONDAY, desk, fill  # noqa: F401  desk is a fixture

FRIDAY = date(2026, 11, 27)
KEY = example_ws_night.KEY
VWAP = {"entry_from": "12:30", "entry_until": "14:30", "min_morning_ret_pct": 0.3, "vwap_hold_pct": 65.0, "gap_min_pct": -1.5,
        "gap_max_pct": 2.0, "chase_pct": 0.6, "stop_min": 1.5, "stop_max": 1.5, "stop_atr_mult": 1.0, "trail_atr_mult": 0.0, "risk_pct": 0.4}
NIGHT = {**VWAP, "hold_days": 1, "exit_time": "09:00"}
DAY = {**VWAP, "hold_days": 0, "exit_time": "15:20"}


def moment(day: date, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day.isoformat()}T{clock}").replace(tzinfo=KST)


def tick(symbol, hhmmss, price, high, acc_volume, acc_amount, ask=None, bid=None):
    return Tick(symbol, hhmmss, price, 50000, high, 50000, ask or price + 5, bid or price, 100, acc_volume, False, 0.0, acc_amount)


def morning(eng, symbol="091160"):
    """Strong above the VWAP all morning: open 50,000, morning high 50,600."""
    for t in (tick(symbol, "090500", 50200, 50250, 1000, 50_100_000), tick(symbol, "100000", 50450, 50500, 5000, 251_500_000),
              tick(symbol, "122000", 50550, 50600, 10000, 503_500_000)):
        assert eng.on_tick(t, t.hhmmss) == []


def breakout(eng, symbol="091160"):
    return eng.on_tick(tick(symbol, "123500", 50650, 50650, 11000, 554_150_000), "12:35:00")


def vwap_engine(params, max_positions=3, symbols=("091160",), key=KEY):
    base = [SymbolBaseline(s, s, 50000.0, 2.5, 500.0, None, True) for s in symbols]
    ws_engine = getattr(service.STRATEGIES.get(key), "WS_ENGINE", "")
    return build_engine(key, params, 1_000_000, max_positions, base, ws_engine=ws_engine)


@pytest.fixture(autouse=True)
def registered(monkeypatch):
    monkeypatch.setitem(service.STRATEGIES, KEY, example_ws_night)


# 1. No time exit on the day of entry, from ticks or from force_eod_exits.
def test_night_engine_sends_no_time_exit_after_1520():
    eng = vwap_engine(NIGHT)
    assert isinstance(eng, VwapMomentumEngine) and eng.hold_days == 1
    morning(eng)
    entry, = breakout(eng)
    assert entry.kind == "entry" and entry.reason == "vwap_mom_breakout"
    for clock in ("152000", "152500", "152959"):
        assert eng.on_tick(tick("091160", clock, 51400, 51500, 20000, 1_015_000_000), clock) == []
    assert eng.force_eod_exits("15:20:00") == [] and eng.force_eod_exits("15:29:00") == []
    assert eng.states["091160"].state == "holding"


def test_day_version_of_the_same_engine_still_exits_at_1520():
    eng = vwap_engine(DAY)
    assert eng.hold_days == 0
    morning(eng)
    breakout(eng)
    out, = eng.on_tick(tick("091160", "152000", 51400, 51500, 20000, 1_015_000_000), "15:20:00")
    assert (out.kind, out.reason) == ("exit", "time_1520")
    other = vwap_engine(DAY)
    morning(other)
    breakout(other)
    assert [e.reason for e in other.force_eod_exits("15:20:00")] == ["time_1520"]


def test_engine_choice_follows_ws_engine_and_keeps_old_keys():
    base = [SymbolBaseline("091160", "x", 50000.0, 2.5, 500.0, None, True)]
    assert type(build_engine("etf_ws_vwap_mom", DAY, 1, 1, base)) is VwapMomentumEngine
    assert type(build_engine("etf_ws_orb", DAY, 1, 1, base)) is OrBreakoutEngine
    assert type(build_engine("unknown", DAY, 1, 1, base)) is OrBreakoutEngine
    assert type(build_engine("anything_new", NIGHT, 1, 1, base, ws_engine="vwap_mom")) is VwapMomentumEngine


# 2. The stop of the day of entry is sent as before.
def test_night_engine_stops_out_on_the_day_of_entry():
    eng = vwap_engine(NIGHT)
    morning(eng)
    entry, = breakout(eng)
    stop = eng.states["091160"].stop_price
    out, = eng.on_tick(tick("091160", "140000", stop - 5, 50655, 15000, 760_000_000), "14:00:00")
    assert (out.kind, out.reason, out.qty) == ("exit", "stop", entry.qty)


@pytest.mark.parametrize("bad", [dict(hold_days=0), dict(hold_days=2), dict(hold_days=True), dict(hold_days=1.0), dict(hold_days=1.9),
                                 dict(exit_time="15:20"), dict(exit_time="9:00"), dict(exit_time="08:60"), dict(exit_time="09:00:00")])
def test_params_of_the_example_are_checked(bad):
    example_ws_night.Params().check()
    with pytest.raises(ValueError):
        example_ws_night.Params(**bad).check()


@pytest.fixture
def night(desk, signed_in):
    """A live overnight assignment of 005930 and a passed version. Returns (db, account, assignment, version, spec, cfg)."""
    db, account = desk
    strategy = Strategy(key=KEY, name="예시 오버나잇", description="test")
    version = StrategyVersion(version_no=1, params=example_ws_night.Params().to_json(), status="passed")
    strategy.versions.append(version)
    group = WatchGroup(user_id=account.user_id, name="오버나잇")
    group.items.append(WatchItem(symbol="005930", name="삼성전자"))
    db.add_all([strategy, group])
    db.flush()
    assignment = StrategyAssignment(account_id=account.account_id, version_id=version.version_id, watch_group_id=group.group_id,
                                    budget_krw=500000, max_positions=1, enabled=True)
    db.add(assignment)
    for day, is_open in ((FRIDAY, True), (date(2026, 11, 28), False), (date(2026, 11, 29), False), (MONDAY.date(), True),
                         (date(2026, 12, 30), True), (date(2026, 12, 31), False), (date(2027, 1, 1), False), (date(2027, 1, 4), True)):
        db.merge(MarketDay(day=day, is_open=is_open))
    db.commit()
    assert signed_in.put("/api/daytrade/config", json=dict(enabled=True, mode="live", budget_krw=500000, max_positions=1)).status_code == 200
    cfg = db.scalar(select(DaytradeConfig))
    spec = runner.ActiveAssignmentSpec(assignment.assignment_id, account.account_id, version.version_id, KEY, "예시 오버나잇", 1,
                                       dict(version.params), 500000, 1, ["005930"])
    return db, account, assignment, version, spec, cfg


def signal(cfg, spec, kind, day):
    entry = kind == "entry"
    ev = SignalEvent(kind, "005930", "삼성전자", "vwap_mom_breakout" if entry else "stop", 50000 if entry else 49000,
                     50000 if entry else 49000, 2, 1.5, 0)
    trace = latency.Trace(time.monotonic())
    trace.mark("signal")
    return dispatch.Signal(cfg.config_id, cfg.updated_at, cfg.mode, spec, ev, day, 0.6, trace)


def held_plan(db, account, assignment, version, trade_date=FRIDAY, symbol="005930", qty=10, avg=84_000):
    plan = TradePlan(account_id=account.account_id, assignment_id=assignment.assignment_id, version_id=version.version_id, trade_date=trade_date,
                     symbol=symbol, name="삼성전자", budget_krw=500_000, stop_pct=1.5, trail_pct=0, exit_time="09:00", hold_days=1,
                     state="holding", held_qty=qty, avg_entry_krw=avg, highest_krw=avg, bought_krw=qty * avg)
    db.add(plan)
    db.commit()
    return plan


class Bars:
    def __init__(self, day):
        self.day = day

    def bars_of(self, symbol):
        return self.day

    def history(self, symbol):
        return history(end=MONDAY.date())


def exits(db, plan):
    return db.scalars(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == "exit").order_by(OrderIntent.intent_id)).all()


# 2 and 6. A live entry records hold_days 1, a restart on the day of entry restores it without a time exit, and its stop sells.
def test_live_entry_keeps_hold_days_and_restart_on_entry_day_keeps_the_night(night, fake):
    db, account, assignment, version, spec, cfg = night
    buy = signal(cfg, spec, "entry", MONDAY.date())
    pos = dispatch.execute(buy, None)
    plan = db.get(TradePlan, pos.plan_id)
    assert (plan.hold_days, plan.exit_time) == (1, "09:00")
    fill(fake, fake.placed[0]["odno"], 2, 50000)
    executor.settle(db, account)
    eng = vwap_engine(spec.params, max_positions=1, symbols=("005930",))
    dispatch.restore(db, spec, eng, MONDAY.date())
    st = eng.states["005930"]
    assert st.state == "holding" and st.qty == 2 and eng.carried_seats == 0
    assert eng.on_tick(tick("005930", "152100", 50100, 50200, 1, 1), "15:21:00") == []
    assert eng.force_eod_exits("15:21:00") == []
    out, = eng.on_tick(tick("005930", "152500", 49000, 50200, 1, 1), "15:25:00")
    assert out.reason == "stop"
    dispatch.execute(signal(cfg, spec, "exit", MONDAY.date()), st.plan_id)
    assert len(fake.placed) == 2 and fake.placed[1]["sll_buy_dvsn_cd"] == "01"


# 1. The watcher, as the fallback seller, adds no time exit on the day of entry either.
def test_watcher_keeps_the_position_through_the_close_of_the_entry_day(night, fake):
    db, account, assignment, version, _, _ = night
    plan = held_plan(db, account, assignment, version, trade_date=MONDAY.date())
    feed = Bars(flat_day(MONDAY.date(), price=84_000))
    for clock in ("15:20:05", "15:25:05", "15:31:05", "15:39:05"):
        db.clock["now"] = moment(MONDAY.date(), clock)
        watcher.advance(db, plan, feed, db.clock["now"])
    assert exits(db, plan) == [] and plan.state == "holding" and fake.placed == []


# 3. One opening auction sale, left alone during the auction. Then 4: unfilled, the watcher's time exit takes over.
def test_next_session_sells_once_in_the_opening_auction_then_the_watcher_takes_over(night, fake):
    db, account, assignment, version, _, _ = night
    plan = held_plan(db, account, assignment, version)
    executor.settle(db, account)          # the balance prices 005930 at 84,500
    feed = Bars(flat_day(MONDAY.date(), price=84_000))
    db.clock["now"] = moment(MONDAY.date(), "08:51:05")
    assert auction.run_opening_exits(db, db.clock["now"]) == 0        # before the window
    for n, clock in enumerate(("08:52:05", "08:53:05", "08:56:05", "08:59:05")):
        db.clock["now"] = moment(MONDAY.date(), clock)
        assert auction.run_opening_exits(db, db.clock["now"]) == (1 if n == 0 else 0)
        watcher.advance(db, plan, feed, db.clock["now"])
    sale, = exits(db, plan)
    assert (sale.reason, sale.qty, sale.limit_price_krw) == ("time", 10, floor_price(84_500 * 0.98))
    assert "시가 동시호가" in sale.why and plan.state == "exiting"
    # Still inside the auction at 09:00:30 and 09:01: not taken back, nothing sent beside it.
    for clock in ("09:00:30", "09:01:00"):
        db.clock["now"] = moment(MONDAY.date(), clock)
        watcher.advance(db, plan, feed, db.clock["now"])
    assert len(fake.placed) == 1 and fake.placed[0]["cncl_yn"] == "N"
    # The open fell through the limit: nothing filled. After the auction the order is withdrawn.
    db.clock["now"] = moment(MONDAY.date(), "09:02:05")
    watcher.advance(db, plan, feed, db.clock["now"])
    assert fake.placed[0]["cncl_yn"] == "Y"
    executor.settle(db, account)
    db.refresh(plan)
    assert plan.state == "holding" and plan.held_qty == 10
    db.clock["now"] = moment(MONDAY.date(), "09:03:05")
    watcher.advance(db, plan, feed, db.clock["now"])
    first, second = exits(db, plan)
    assert (second.reason, second.qty) == ("time", 10) and "보유 1거래일 마감" in second.why
    assert len(fake.placed) == 2
    fill(fake, fake.placed[1]["odno"], 10, 83_900)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.close_reason) == ("closed", "time")


def test_opening_sale_that_fills_closes_the_plan(night, fake):
    db, account, assignment, version, _, _ = night
    plan = held_plan(db, account, assignment, version)
    executor.settle(db, account)
    db.clock["now"] = moment(MONDAY.date(), "08:52:05")
    assert auction.run_opening_exits(db, db.clock["now"]) == 1
    fill(fake, fake.placed[0]["odno"], 10, 84_600)
    db.clock["now"] = moment(MONDAY.date(), "09:01:05")
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.close_reason, plan.held_qty) == ("closed", "time", 0)


def test_day_trade_plan_of_an_earlier_day_is_not_sold_by_the_opening_auction(night, fake):
    db, account, assignment, version, _, _ = night
    plan = held_plan(db, account, assignment, version)
    plan.hold_days = 0
    db.commit()
    executor.settle(db, account)
    db.clock["now"] = moment(MONDAY.date(), "08:52:05")
    assert auction.run_opening_exits(db, db.clock["now"]) == 0 and exits(db, plan) == []


# 5. Bought on Wednesday 30 December, sold at the open of Monday 4 January: 31 December and 1 January are closed.
def test_closed_days_move_the_sale_to_the_next_open_session(night, fake):
    db, account, assignment, version, _, _ = night
    plan = held_plan(db, account, assignment, version, trade_date=date(2026, 12, 30))
    executor.settle(db, account)
    for day in (date(2026, 12, 31), date(2027, 1, 1)):
        db.clock["now"] = moment(day, "08:55:05")
        assert auction.run_opening_exits(db, db.clock["now"]) == 0
    fake.order_day = "20270104"
    db.clock["now"] = moment(date(2027, 1, 4), "08:55:05")
    assert auction.run_opening_exits(db, db.clock["now"]) == 1
    sale, = exits(db, plan)
    assert sale.reason == "time" and len(fake.placed) == 1


# 6. A restart overnight: the sale comes from the stored plan, and the new engine counts the seat and the stock.
def test_restart_overnight_still_sells_and_new_engine_counts_the_carried_position(night, fake):
    db, account, assignment, version, spec, _ = night
    plan = held_plan(db, account, assignment, version)
    executor.settle(db, account)
    eng = vwap_engine(spec.params, max_positions=1, symbols=("005930",))     # built fresh on Monday, nothing in memory
    dispatch.restore(db, spec, eng, MONDAY.date())
    assert eng.states["005930"].state == "warming"            # not managed by the engine: the watcher sells it
    assert (eng.carried_seats, eng.carried_symbols) == (1, frozenset({"005930"}))
    db.clock["now"] = moment(MONDAY.date(), "08:52:05")
    assert auction.run_opening_exits(db, db.clock["now"]) == 1
    assert len(fake.placed) == 1


# 7. Until it is sold the carried position takes its seat and its stock. Then both come free.
def test_carried_position_takes_a_seat_and_its_stock_until_sold(night, fake):
    db, account, assignment, version, spec, _ = night
    plan = held_plan(db, account, assignment, version)
    assert dispatch.carried(spec, MONDAY.date()) == (1, frozenset({"005930"}))
    # The same stock: no entry while it is held, but it stays watched.
    same = vwap_engine(spec.params, max_positions=2, symbols=("005930",))
    same.carried_seats, same.carried_symbols = dispatch.carried(spec, MONDAY.date())
    morning(same, "005930")
    assert breakout(same, "005930") == [] and same.states["005930"].state == "watching"
    # Another stock with one seat: the seat is taken, and the stock stays watched until yesterday's position is sold.
    full = vwap_engine(spec.params, max_positions=1, symbols=("091160", "305720"))
    full.carried_seats, full.carried_symbols = dispatch.carried(spec, MONDAY.date())
    morning(full)
    assert breakout(full) == [] and full.states["091160"].state == "watching"
    # The gate refuses the same thing for a buy of another stock: the seat of the assignment is full.
    other = TradePlan(account_id=account.account_id, assignment_id=assignment.assignment_id, version_id=version.version_id,
                      trade_date=MONDAY.date(), symbol="035420", name="NAVER", budget_krw=500_000, stop_pct=1.5, trail_pct=0, hold_days=1, exit_time="09:00")
    db.add(other)
    db.flush()
    intent = executor.new_intent(db, other, "entry", 1, 50_000)
    db.commit()
    assert executor.send(db, intent.intent_id) == "held" and db.get(OrderIntent, intent.intent_id).hold_reason == "max_positions"
    executor.close(db, other, "expired")
    # Sold at the open: seat and stock are free, and the same stock may be bought again in the afternoon.
    plan.state, plan.held_qty, plan.closed_at = "closed", 0, db.clock["now"]
    db.commit()
    assert dispatch.carried(spec, MONDAY.date()) == (0, frozenset())
    same.carried_seats, same.carried_symbols = dispatch.carried(spec, MONDAY.date())
    entry, = breakout(same, "005930")
    assert entry.kind == "entry"
    full.carried_seats, full.carried_symbols = dispatch.carried(spec, MONDAY.date())
    entry, = breakout(full)
    assert entry.kind == "entry"
    # A seat filled by today's own position still skips the next stock, as before.
    morning(full, "305720")
    skip, = breakout(full, "305720")
    assert (skip.kind, skip.reason) == ("skip", "max_positions")


def test_day_trade_engine_never_reads_carried_positions(night, fake):
    db, account, assignment, version, spec, _ = night
    held_plan(db, account, assignment, version)
    eng = vwap_engine(DAY, max_positions=1, symbols=("005930",), key="etf_ws_vwap_mom")
    dispatch.restore(db, spec, eng, MONDAY.date())
    assert (eng.carried_seats, eng.carried_symbols) == (0, frozenset())


# The formal backtest of the overnight version sells at the open of the next session.
def test_backtest_sells_at_the_next_sessions_open(monkeypatch):
    monday, tuesday = date(2026, 11, 2), date(2026, 11, 3)
    nxt = flat_day(tuesday, price=10_700)
    days = history() + [breakout_day(monday), nxt]
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [d for d in days if start <= d.day <= end])
    account = bt_engine.Account(budget_krw=1_000_000, max_order_krw=300_000, max_positions=1, slippage_pct=0, fee_pct=0)
    result = bt_engine.run(["AAA111"], monday, tuesday, example_ws_night.Params(), account, strategy=example_ws_night)
    trade, = result.trades
    assert (trade.day, trade.exit_day, trade.exit_at, trade.exit_reason) == (monday, tuesday, "09:00", "time")
    assert trade.exit_price == pytest.approx(10_700.0)
    # The day version of the same entries sells at 15:20 of the day of entry.
    same_day = bt_engine.run(["AAA111"], monday, tuesday, example_ws_night._day(example_ws_night.Params()), account, strategy=example_ws_night)
    assert [(t.exit_day, t.exit_at) for t in same_day.trades] == [(monday, "15:20")]
    assert np.isfinite(trade.net_pnl_krw)


# 4. The day after, only the opening auction holds the watcher back. In the closing auction it sells as usual.
def test_next_day_closing_auction_still_sells_a_real_time_overnight_plan(night, fake):
    db, account, assignment, version, _, _ = night
    plan = held_plan(db, account, assignment, version)       # the opening sale did not happen: say trading was halted
    executor.settle(db, account)
    db.clock["now"] = moment(MONDAY.date(), "15:21:05")
    watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=84_000)), db.clock["now"])
    sale, = exits(db, plan)
    assert sale.reason == "time" and len(fake.placed) == 1


def test_auction_overnight_plan_keeps_waiting_in_both_auctions(night, fake, monkeypatch):
    db, account, assignment, version, _, _ = night
    monkeypatch.setitem(service.STRATEGIES, KEY, SimpleNamespace(KEY=KEY, EXECUTION_MODE="auction_overnight"))
    plan = held_plan(db, account, assignment, version)
    executor.settle(db, account)
    feed = Bars(flat_day(MONDAY.date(), price=84_000))
    for clock in ("08:55:05", "15:21:05", "15:29:05"):
        db.clock["now"] = moment(MONDAY.date(), clock)
        watcher.advance(db, plan, feed, db.clock["now"])
    assert exits(db, plan) == [] and fake.placed == []


class Quiet(Bars):
    """The watcher's feed for a whole round: no reading leaves, and the background reading is not due."""

    def __init__(self, day):
        super().__init__(day)
        self.today, self.past, self.chosen, self.background_at = {}, {}, {}, MONDAY + timedelta(days=9)

    def refresh(self, symbols, at, full=frozenset()):
        pass

    def prices(self, symbols):
        return {}


def rounds(db, feed, clocks):
    for clock in clocks:
        db.clock["now"] = moment(MONDAY.date(), clock)
        watcher.round_(db, feed, db.clock["now"])


# 10. Whole watcher rounds: one opening auction sale at 08:52, nothing beside it and nothing taken back until 09:01.
def test_whole_rounds_send_one_opening_sale_and_leave_it_alone(night, fake, monkeypatch):
    db, account, assignment, version, _, _ = night
    monkeypatch.setattr(watcher.supply, "collect_due", lambda *_: 0)
    plan = held_plan(db, account, assignment, version)
    feed = Quiet(flat_day(MONDAY.date(), price=84_000))
    feed.day = MONDAY.date()
    rounds(db, feed, ["08:52:03"])
    db.refresh(plan)
    assert len(fake.placed) == 1 and plan.state == "exiting"
    sale, = exits(db, plan)
    assert (sale.reason, sale.qty, sale.status) == ("time", 10, "accepted") and "시가 동시호가" in sale.why
    rounds(db, feed, ["08:53:03", "08:56:03", "08:58:03", "08:59:03", "09:00:03", "09:01:00"])
    db.refresh(plan)
    assert len(fake.placed) == 1 and fake.placed[0]["cncl_yn"] == "N" and len(exits(db, plan)) == 1 and plan.state == "exiting"


# 3. Yesterday's stop that was never sent goes out first at 08:52, in the opening auction, instead of the new sale.
def test_yesterdays_unsent_stop_goes_out_in_the_opening_auction(night, fake, monkeypatch):
    db, account, assignment, version, _, _ = night
    monkeypatch.setattr(watcher.supply, "collect_due", lambda *_: 0)
    plan = held_plan(db, account, assignment, version)
    stop = executor.new_intent(db, plan, "exit", 10, floor_price(82_700 * 0.98), reason="stop", expected_price=82_700)
    stop.status, stop.hold_reason = "held", "nothing_sellable"
    db.commit()
    feed = Quiet(flat_day(MONDAY.date(), price=84_000))
    feed.day = MONDAY.date()
    rounds(db, feed, ["08:52:03", "08:53:03"])
    sent, = exits(db, plan)
    assert (sent.intent_id, sent.reason, sent.status) == (stop.intent_id, "stop", "accepted")
    assert len(fake.placed) == 1 and fake.placed[0]["ord_unpr"] == str(floor_price(82_700 * 0.98))


# 5. The formal backtest leaves out an overnight entry whose next session is not stored. Others are unchanged.
def test_backtest_leaves_out_an_overnight_entry_on_the_last_stored_day(monkeypatch):
    monday = date(2026, 11, 2)
    days = history() + [breakout_day(monday)]
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [d for d in days if start <= d.day <= end])
    account = bt_engine.Account(budget_krw=1_000_000, max_order_krw=300_000, max_positions=1, slippage_pct=0, fee_pct=0)
    assert bt_engine.run(["AAA111"], monday, monday, example_ws_night.Params(), account, strategy=example_ws_night).trades == []
    # The day version of the same entries, and a swing rule kept one day, still trade on that day.
    same_day = bt_engine.run(["AAA111"], monday, monday, example_ws_night._day(example_ws_night.Params()), account, strategy=example_ws_night)
    assert [(t.exit_day, t.exit_at) for t in same_day.trades] == [(monday, "15:20")]
    swing = bt_engine.run(["AAA111"], monday, monday, example_range.Params(hold_days=1), account, strategy=example_range)
    assert len(swing.trades) == 1
