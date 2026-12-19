"""The 15-minute gap hold variant is observed only: live orders, shadow events and shadow totals stay the same."""
import asyncio
import gc
import logging
import threading
import time
import weakref
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, text

from app.db import engine
from app.models import DaytradeConfig, DaytradeEvent, DaytradeObservation, OrderIntent, TradePlan
from app.realtime import dispatch, observe, runner
from app.realtime.engine import OrBreakoutEngine, SymbolBaseline, VwapMomentumEngine
from app.realtime.kis_ws import Tick
from tests.test_execution_latency import live  # noqa: F401
from tests.test_trading import MONDAY, desk  # noqa: F401

INSIDE, GAPPED = "069500", "091160"  # +0.5% and +3.0% open gaps against a 10,000 close
OPEN = {INSIDE: 10050, GAPPED: 10300}
BASELINES = [SymbolBaseline(s, s, 10000.0, 1.0, 500.0, None, True) for s in (INSIDE, GAPPED)]


def tick(symbol, hhmmss, price, open_=None):
    return Tick(symbol, hhmmss, price, open_ or OPEN[symbol], price, price, price + 5, price, 10, 100, False, 0.0)


def day_ticks(gapped_minute=None, drop_minute=None, after_open=()):
    """One tick per minute 09:00 to 09:29, a breakout of both at 09:30, a stop on GAPPED, 15:20 exit."""
    out = []
    for m in range(30):
        clock = f"09{m:02d}30"
        out.append(tick(INSIDE, clock, 10050 + (30 if m % 2 else 0)))
        if m == drop_minute:
            continue
        price = 10330 if m == 20 else 10310 if m == 14 else 10300 + (10 if m % 3 else 0)
        if gapped_minute and m in gapped_minute:
            price = gapped_minute[m]
        out.append(tick(GAPPED, clock, price))
    out += [tick(INSIDE, "093010", 10090), tick(GAPPED, "093010", 10340)]
    out += list(after_open)
    out += [tick(GAPPED, "100000", 10180), tick(INSIDE, "152000", 10120), tick(GAPPED, "152000", 10200)]
    return out


def base_engine(budget=1_000_000, **over):
    return OrBreakoutEngine({**over}, budget, 3, BASELINES)


def run(engine, ticks):
    return [(t.hhmmss, ev) for t in ticks for ev in engine.on_tick(t, t.hhmmss)]


def test_observer_writes_only_gap_excluded_symbol_and_leaves_base_events_unchanged():
    ticks = day_ticks()
    alone = run(base_engine(), ticks)
    base, obs = base_engine(), observe.GapHoldObserver({}, 1_000_000, 3, BASELINES)
    together, seen = [], []
    for t in ticks:
        together += [(t.hhmmss, ev) for ev in base.on_tick(t, t.hhmmss)]
        seen += obs.on_tick(t, t.hhmmss)
    assert together == alone
    assert {ev.symbol for _, ev in alone} == {INSIDE}
    assert base.states[GAPPED].skip_reason == "gap_out_of_range"
    assert [(ev.symbol, ev.kind, ev.reason) for ev in seen] == [(GAPPED, "entry", "or_breakout"), (GAPPED, "exit", "stop")]
    # The inside symbol is still in the observer's virtual book, so the position limit matches the variant account.
    assert obs.states[INSIDE].state == "done"


def test_observed_fill_stop_and_cost_equal_the_shadow_engine():
    """Same entry, stop, exit and fee as the shadow engine that is allowed the wider gap."""
    ticks = day_ticks()
    wide = [ev for _, ev in run(base_engine(gap_max_pct=6.0), ticks) if ev.symbol == GAPPED]
    seen = [ev for _, ev in run(observe.GapHoldObserver({}, 1_000_000, 3, BASELINES), ticks)]
    assert seen == wide and seen[1].pnl_krw < 0


@pytest.mark.parametrize("change,reason", [
    (dict(gapped_minute={7: 10240}), "gap_hold_low_broken"),
    (dict(gapped_minute={14: 10290}), "gap_hold_close_below_open"),
    (dict(drop_minute=5), "gap_hold_missing_minute"),
])
def test_failed_hold_is_recorded_as_skip_without_entry(change, reason):
    seen = [ev for _, ev in run(observe.GapHoldObserver({}, 1_000_000, 3, BASELINES), day_ticks(**change))]
    assert [(ev.symbol, ev.kind, ev.reason) for ev in seen] == [(GAPPED, "skip", reason)]


def test_hold_uses_only_the_first_fifteen_minutes():
    # A dip at 09:20 is after the hold window and is not part of the judgment.
    seen = run(observe.GapHoldObserver({}, 1_000_000, 3, BASELINES), day_ticks(gapped_minute={20: 10100}))
    assert seen[0][1].kind == "entry"
    # The 09:30 decision is the same whatever happens later in the day.
    calm = run(observe.GapHoldObserver({}, 1_000_000, 3, BASELINES), day_ticks())
    crash = run(observe.GapHoldObserver({}, 1_000_000, 3, BASELINES),
                day_ticks(after_open=[tick(GAPPED, "093100", 9000), tick(GAPPED, "093200", 9000)]))
    assert calm[0] == crash[0] and calm[0][0] == "093010"
    # A window that would close after the decision is refused.
    with pytest.raises(ValueError):
        observe.GapHoldObserver({"or_minutes": 10}, 1_000_000, 3, BASELINES)


def test_gap_beyond_the_observe_range_is_skipped():
    ticks = [tick(GAPPED, t.hhmmss, t.price + 400, 10700) if t.symbol == GAPPED else t for t in day_ticks()]
    seen = [ev for _, ev in run(observe.GapHoldObserver({}, 1_000_000, 3, BASELINES), ticks)]
    assert [(ev.kind, ev.reason) for ev in seen] == [("skip", "gap_outside_observe_range")]


def test_switch_and_engine_kind(monkeypatch):
    spec = SimpleNamespace(assignment_id=None, version_id=1, budget_krw=1_000_000, max_positions=3, params={},
                           strategy_name="ORB", version_no=1)
    engines = [(spec, base_engine()), (spec, VwapMomentumEngine({}, 1_000_000, 3, BASELINES))]
    monkeypatch.setenv(observe.ENV_SWITCH, "0")
    assert observe.build(engines) == [] and observe.start(1, "shadow", engines, MONDAY.date()) is None
    monkeypatch.delenv(observe.ENV_SWITCH)
    built = observe.build(engines)
    assert len(built) == 1 and isinstance(built[0][1], observe.GapHoldObserver)


# Stream level. Ticks arrive 5 ms apart as from the socket. Ordering is fixed by waiting on facts
# (a broker receipt, a blocked observer), never by wall-clock bounds. LIVENESS only stops a hung test.
LIVENESS = 30.0


@pytest.fixture(autouse=True)
def fresh_days():
    observe._failed_days.clear()
    yield
    observe._failed_days.clear()


def _wait(condition, what):
    end = time.monotonic() + LIVENESS
    while not condition():
        assert time.monotonic() < end, what
        time.sleep(0.005)


def _stream(cfg, spec, ticks, rt=None, before=None):
    """before: {hhmmss: condition}; the first tick at that clock waits until the condition holds."""
    waits = dict(before or {})

    async def stream():
        for t in ticks:
            condition = waits.pop(t.hhmmss, None)
            if condition:
                end = time.monotonic() + LIVENESS
                while not condition():
                    assert time.monotonic() < end, t.hhmmss
                    await asyncio.sleep(0.005)
            yield replace(t, recv_monotonic=time.monotonic())
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.05)
    engines = [(spec, base_engine(spec.budget_krw))]
    asyncio.run(runner._stream(SimpleNamespace(ticks=stream), cfg, engines, MONDAY.date(), spec.symbols, (), (), rt))


def _start(cfg, spec, previous=None, day=None):
    return observe.start(cfg.config_id, cfg.mode, [(spec, base_engine(spec.budget_krw))], day or MONDAY.date(), previous)


def _finish(rt):
    assert rt.settle(LIVENESS)
    rt.stop()
    assert rt.join(LIVENESS)


def _events(db):
    cols = ("trade_date", "symbol", "mode", "event_type", "reason", "trigger_price_krw", "quoted_price_krw",
            "fill_price_krw", "slippage_bps", "qty", "pnl_krw", "return_pct")
    return [tuple(getattr(e, c) for c in cols) for e in db.scalars(select(DaytradeEvent).order_by(DaytradeEvent.event_id))]


def _observations(db):
    db.expire_all()
    return db.scalars(select(DaytradeObservation).order_by(DaytradeObservation.observation_id)).all()


def _spec(live):
    _, account, assignment, _ = live
    return runner.ActiveAssignmentSpec(assignment.assignment_id, account.account_id, assignment.version_id,
                                       "etf_ws_orb", "ORB", 1, {}, 600_000, 3, [INSIDE, GAPPED])


def _setup(live, monkeypatch, mode):
    db, _, _, switch = live
    switch(mode=mode)
    monkeypatch.setattr(runner, "now", lambda: MONDAY)
    return db, db.scalar(select(DaytradeConfig)), _spec(live)


def _recorded_execute(monkeypatch, note=lambda: None):
    """Replaces the order worker's call; records the job and note() at the moment the worker took it."""
    taken = []
    monkeypatch.setattr(dispatch, "execute", lambda job, plan_id: taken.append((job.mode, job.event, note())))
    return taken


def _stuck_observer(monkeypatch):
    """The observer's first tick blocks until released, standing in for any slow computation."""
    entered, release = threading.Event(), threading.Event()
    real = observe.GapHoldObserver.on_tick

    def stuck(self, tick, at):
        entered.set()
        release.wait(LIVENESS)
        return real(self, tick, at)
    monkeypatch.setattr(observe.GapHoldObserver, "on_tick", stuck)
    return entered, release


def _stuck_database(monkeypatch):
    """Every observer session blocks on entry until released, standing in for a hung database."""
    entered, release = threading.Event(), threading.Event()
    real = observe._session

    def stuck():
        entered.set()
        release.wait(LIVENESS)
        return real()
    monkeypatch.setattr(observe, "_session", stuck)
    return entered, release


def _baseline(cfg, spec, monkeypatch):
    taken = _recorded_execute(monkeypatch)
    _stream(cfg, spec, day_ticks(), before={"152000": lambda: taken})
    return [(mode, ev) for mode, ev, _ in taken]


def test_shadow_stream_events_and_totals_unchanged_with_observer(live, signed_in, monkeypatch):
    db, cfg, spec = _setup(live, monkeypatch, "shadow")
    query = {"trade_date": MONDAY.date().isoformat()}
    keys = ("entries", "exits", "skips", "net_pnl_krw", "shadow_day_pnl_krw", "shadow_day_exits")

    def totals():
        summary = signed_in.get("/api/daytrade", params=query).json()["summary"]
        return {k: summary[k] for k in keys}

    _stream(cfg, spec, day_ticks())
    without, summary = _events(db), totals()
    db.execute(delete(DaytradeEvent))
    db.commit()

    rt = _start(cfg, spec)
    _stream(cfg, spec, day_ticks(), rt)
    _finish(rt)
    assert _events(db) == without and {e[1] for e in without} == {INSIDE}
    assert totals() == summary and summary["shadow_day_exits"] == 1
    rows = _observations(db)
    assert [(r.symbol, r.event_type, r.reason, r.mode, r.variant, r.restored) for r in rows] == [
        (GAPPED, "entry", "or_breakout", "shadow", "gap_hold_15", False), (GAPPED, "exit", "stop", "shadow", "gap_hold_15", False)]
    assert rows[0].fill_price_krw == 10345 and rows[0].gap_pct == 3 and rows[0].hold_low_krw == 10300
    assert rows[0].hold_close_krw == 10310 and rows[1].pnl_krw < 0
    assert db.scalar(select(TradePlan)) is None and db.scalar(select(OrderIntent)) is None


def _live_trail(db, fake):
    db.expire_all()
    plans = [(p.symbol, p.state, p.held_qty, p.stop_pct, p.line_price_krw, p.chase_limit_krw)
             for p in db.scalars(select(TradePlan).order_by(TradePlan.plan_id))]
    intents = [(i.purpose, i.qty, i.limit_price_krw, i.status, i.hold_reason)
               for i in db.scalars(select(OrderIntent).order_by(OrderIntent.intent_id))]
    calls = [{k: v for k, v in row.items() if "time" not in k.lower()} for row in fake.placed]
    events = [e[1:5] for e in _events(db)]
    return plans, intents, calls, events


def test_live_orders_plans_and_broker_calls_unchanged_with_observer(live, fake, monkeypatch):
    """The real executor and fake broker run. The 15:20 tick waits for the broker's buy receipt."""
    db, cfg, spec = _setup(live, monkeypatch, "live")
    receipt = {"152000": lambda: fake.placed}
    _stream(cfg, spec, day_ticks(), before=receipt)
    without = _live_trail(db, fake)
    assert {p[0] for p in without[0]} == {INSIDE} and len(without[2]) == 1, without
    db.execute(delete(TradePlan))
    db.execute(delete(DaytradeEvent))
    db.commit()
    fake.placed.clear()

    rt = _start(cfg, spec)
    _stream(cfg, spec, day_ticks(), rt, before={"152000": lambda: fake.placed})
    _finish(rt)
    assert _live_trail(db, fake) == without
    assert {(r.symbol, r.mode) for r in _observations(db)} == {(GAPPED, "live")}


def test_stuck_observer_does_not_hold_ticks_or_orders(live, monkeypatch):
    """The order worker takes the 09:30 entry while the observer is still stuck on its first tick."""
    db, cfg, spec = _setup(live, monkeypatch, "live")
    baseline = _baseline(cfg, spec, monkeypatch)
    entered, release = _stuck_observer(monkeypatch)
    taken = _recorded_execute(monkeypatch, note=lambda: entered.is_set() and not release.is_set())
    rt = _start(cfg, spec)
    _stream(cfg, spec, day_ticks(), rt, before={"093010": entered.is_set, "152000": lambda: taken})
    assert [(m, ev) for m, ev, _ in taken] == baseline and all(stuck for _, _, stuck in taken)
    assert not rt.settle(0)  # the stream returned with the observer still holding work
    release.set()
    _finish(rt)


def test_full_queue_drops_the_observation_not_the_tick(live, monkeypatch):
    db, cfg, spec = _setup(live, monkeypatch, "live")
    baseline = _baseline(cfg, spec, monkeypatch)
    monkeypatch.setattr(observe, "TICK_QUEUE", 3)
    entered, release = _stuck_observer(monkeypatch)
    taken = _recorded_execute(monkeypatch)
    rt = _start(cfg, spec)
    _stream(cfg, spec, day_ticks(), rt, before={"152000": lambda: taken})
    assert rt.reason == "tick_queue_full" and [(m, ev) for m, ev, _ in taken] == baseline
    release.set()
    _finish(rt)
    assert _observations(db) == []


def test_blocked_log_output_does_not_hold_ticks_or_orders(live, monkeypatch):
    """Re-review 1: a full queue only sets a flag on the loop; the stuck log handler runs on the observer thread."""
    db, cfg, spec = _setup(live, monkeypatch, "live")
    baseline = _baseline(cfg, spec, monkeypatch)
    monkeypatch.setattr(observe, "TICK_QUEUE", 3)
    entered, release = _stuck_observer(monkeypatch)
    log_release, callers = threading.Event(), []

    class StuckHandler(logging.Handler):
        def emit(self, record):
            callers.append(threading.current_thread().name)
            log_release.wait(LIVENESS)
    handler = StuckHandler(logging.ERROR)
    observe.log.addHandler(handler)
    try:
        taken = _recorded_execute(monkeypatch, note=lambda: not log_release.is_set())
        rt = _start(cfg, spec)
        _stream(cfg, spec, day_ticks(), rt, before={"152000": lambda: taken})
        assert rt.reason == "tick_queue_full" and callers == []
        assert [(m, ev) for m, ev, _ in taken] == baseline
        release.set()
        _wait(lambda: callers, "observer thread logs the stop")
        assert callers == ["gap-hold-observer"]
    finally:
        log_release.set()
        observe.log.removeHandler(handler)
    _finish(rt)


def test_observer_exception_stops_only_the_observer(live, monkeypatch):
    db, cfg, spec = _setup(live, monkeypatch, "shadow")

    def boom(self, tick, at):
        raise RuntimeError("observer bug")
    monkeypatch.setattr(observe.GapHoldObserver, "on_tick", boom)
    rt = _start(cfg, spec)
    _stream(cfg, spec, day_ticks(), rt)
    _finish(rt)
    assert rt.reason == "compute_failed:RuntimeError"
    assert {e[1] for e in _events(db)} == {INSIDE} and _observations(db) == []


def test_failed_day_is_not_restarted_by_a_setup_change(live, monkeypatch):
    """Re-review 4: after a failure the same day stays off for a new runtime; the next day starts again."""
    db, cfg, spec = _setup(live, monkeypatch, "shadow")
    monkeypatch.setattr(observe.GapHoldObserver, "on_tick", lambda self, tick, at: 1 / 0)
    rt = _start(cfg, spec)
    _stream(cfg, spec, day_ticks(), rt)
    _finish(rt)
    assert rt.reason.startswith("compute_failed")
    assert _start(cfg, spec, previous=rt) is None
    tomorrow = _start(cfg, spec, day=MONDAY.date() + timedelta(days=1))
    assert tomorrow is not None
    tomorrow.stop()
    assert tomorrow.join(LIVENESS)


def test_locked_observation_table_times_out_on_the_observer_connection(live, monkeypatch):
    """A real table lock: the observer gives up within its lock timeout while orders go on."""
    db, cfg, spec = _setup(live, monkeypatch, "live")
    taken = _recorded_execute(monkeypatch)
    with engine().connect() as locker:
        locker.execute(text("LOCK TABLE daytrade_observations IN ACCESS EXCLUSIVE MODE"))
        rt = _start(cfg, spec)
        _stream(cfg, spec, day_ticks(), rt, before={"152000": lambda: taken})
        assert [ev.symbol for _, ev, _ in taken] == [INSIDE]
        assert rt.join(LIVENESS)  # ended while the lock is still held
        locker.rollback()
    assert rt.reason.startswith(("restore_failed", "write_failed"))
    assert observe._db_engine().pool.size() == 1 and _observations(db) == []


def test_startup_and_reconnect_do_not_wait_for_a_hung_observer_database(live, monkeypatch):
    """start() and the stream's shutdown return while every observer session is hung."""
    db, cfg, spec = _setup(live, monkeypatch, "live")
    baseline = _baseline(cfg, spec, monkeypatch)
    entered, release = _stuck_database(monkeypatch)
    taken = _recorded_execute(monkeypatch, note=lambda: entered.is_set() and not release.is_set())
    box = []
    starter = threading.Thread(target=lambda: box.append(_start(cfg, spec)))
    starter.start()
    starter.join(LIVENESS)
    assert not starter.is_alive() and box[0] is not None
    rt = box[0]
    _stream(cfg, spec, day_ticks(), rt, before={"090030": entered.is_set, "152000": lambda: taken})
    assert [(m, ev) for m, ev, _ in taken] == baseline and all(stuck for _, _, stuck in taken)
    assert not rt.settle(0) and not release.is_set()
    release.set()
    _finish(rt)
    assert [r.event_type for r in _observations(db)] == ["entry", "exit"]


def test_writer_start_failure_stops_the_compute_thread(live, monkeypatch):
    """Re-review 3: if the writer thread cannot start, the started compute thread is told to stop."""
    db, cfg, spec = _setup(live, monkeypatch, "shadow")
    made = []

    class Recorded(observe.ObserverRuntime):
        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            made.append(self)
    real_start = threading.Thread.start

    def start(thread):
        if thread.name == "gap-hold-writer":
            raise RuntimeError("can't start new thread")
        return real_start(thread)
    monkeypatch.setattr(observe, "ObserverRuntime", Recorded)
    monkeypatch.setattr(threading.Thread, "start", start)
    assert _start(cfg, spec) is None
    monkeypatch.setattr(threading.Thread, "start", real_start)
    rt = made[0]
    assert rt.reason == "thread_start_failed" and rt.stopped.is_set()
    rt._compute.join(LIVENESS)
    assert not rt._compute.is_alive()


def test_runtime_chain_releases_previous_runtimes(live, monkeypatch):
    """Re-review 2: a new runtime drops its link to the previous one, so past days can be collected."""
    db, cfg, spec = _setup(live, monkeypatch, "shadow")
    first = _start(cfg, spec)
    second = _start(cfg, spec, previous=first)
    third = _start(cfg, spec, previous=second)
    _wait(lambda: second.previous is None and third.previous is None, "links dropped")
    refs = [weakref.ref(first), weakref.ref(second)]
    assert first.join(LIVENESS) and second.join(LIVENESS)
    del first, second
    # The third runtime's thread lets go once it is past its wait on the second.
    _wait(lambda: gc.collect() is not None and all(r() is None for r in refs), "past runtimes collected")
    third.stop()
    assert third.join(LIVENESS)


def test_rows_keep_their_order_and_restore_ignores_row_order(live, monkeypatch):
    """Finding 4: one writer keeps entry before exit; restore ends a symbol on any exit, whatever its id."""
    db, cfg, spec = _setup(live, monkeypatch, "shadow")
    rt = _start(cfg, spec)
    _stream(cfg, spec, day_ticks(), rt)
    _finish(rt)
    assert [r.event_type for r in _observations(db)] == ["entry", "exit"]

    exit_row, entry_row = (DaytradeObservation(config_id=cfg.config_id, assignment_id=spec.assignment_id,
                           version_id=spec.version_id, trade_date=MONDAY.date(), variant="gap_hold_15", mode="shadow",
                           symbol=INSIDE, event_type=kind, reason="x", fill_price_krw=10000, qty=5, stop_pct=1.5)
                           for kind in ("exit", "entry"))
    db.add(exit_row)
    db.commit()
    db.add(entry_row)
    db.commit()
    obs = observe.GapHoldObserver({}, 1_000_000, 3, BASELINES)
    with observe._session() as s:
        observe.restore(s, cfg.config_id, spec, obs, MONDAY.date())
    assert obs.states[INSIDE].state == "done" and obs.states[GAPPED].state == "done"


def test_restarted_position_exit_is_flagged_and_left_out_of_pnl(live, monkeypatch):
    """Finding 5: no peak or quote survives a restart, so the exit has no P/L and no prior-close price."""
    db, cfg, spec = _setup(live, monkeypatch, "shadow")
    ticks = day_ticks()
    cut = next(i for i, t in enumerate(ticks) if t.hhmmss == "093010" and t.symbol == GAPPED) + 1
    rt = _start(cfg, spec)
    _stream(cfg, spec, ticks[:cut], rt)
    _finish(rt)
    # Restart, then the 15:20 sweep with no new tick for GAPPED.
    rt = _start(cfg, spec)
    rt.offer_eod(MONDAY.replace(hour=15, minute=20))
    _finish(rt)
    entry, exit_ = _observations(db)
    assert exit_.event_type == "exit" and exit_.restored and exit_.pnl_krw is None and exit_.return_pct is None
    assert exit_.quoted_price_krw == entry.fill_price_krw  # the entry price, not the 10,000 prior close


def test_new_setup_waits_on_its_own_thread_for_the_previous_writer(live, monkeypatch):
    """A changed setup must not restore while the previous runtime is still writing, nor make the loop wait."""
    db, cfg, spec = _setup(live, monkeypatch, "shadow")
    rt = _start(cfg, spec)
    _stream(cfg, spec, day_ticks(), rt)
    assert rt.settle(LIVENESS)
    entered, release = _stuck_database(monkeypatch)
    box = []
    starter = threading.Thread(target=lambda: box.append(_start(cfg, spec, previous=rt)))
    starter.start()
    starter.join(LIVENESS)
    assert not starter.is_alive() and rt.stopped.is_set()
    nxt = box[0]
    release.set()
    _wait(lambda: nxt.observers[0][1].states[GAPPED].state == "done", "restored from the old runtime's rows")
    _finish(nxt)
    assert rt.join(LIVENESS)
    # The new runtime restored after the old one finished, so GAPPED is not entered twice.
    assert [r.event_type for r in _observations(db)] == ["entry", "exit"]
    assert nxt.observers[0][1].states[GAPPED].state == "done", nxt.reason
