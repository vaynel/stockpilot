"""Order path regressions. All broker calls use MockTransport."""
import asyncio
import threading
import time
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app import brokers
from app.backtest import service
from app.brokers import latency, pacing
from app.models import DaytradeConfig, DaytradeEvent, OrderIntent, Strategy, StrategyAssignment, StrategyVersion, WatchGroup, WatchItem
from app.realtime import dispatch, runner
from app.realtime.engine import OrBreakoutEngine, SignalEvent, SymbolBaseline
from app.trading import executor
from tests.test_trading import MONDAY, desk, fill, plan_of  # noqa: F401


@pytest.fixture
def live(desk, signed_in, monkeypatch):
    db, account = desk
    key = "test_ws_latency"
    monkeypatch.setitem(service.STRATEGIES, key, SimpleNamespace(KEY=key, EXECUTION_MODE="ws_daytrade"))
    strategy = Strategy(key=key, name="시험", description="test")
    version = StrategyVersion(version_no=1, params={}, status="passed")
    strategy.versions.append(version)
    group = WatchGroup(user_id=account.user_id, name="시험")
    group.items.append(WatchItem(symbol="005930", name="삼성전자"))
    db.add_all([strategy, group])
    db.flush()
    assignment = StrategyAssignment(account_id=account.account_id, version_id=version.version_id, watch_group_id=group.group_id,
                                    budget_krw=500000, max_positions=1, enabled=True)
    db.add(assignment)
    db.commit()

    def switch(enabled=True, mode="live"):
        response = signed_in.put("/api/daytrade/config", json=dict(enabled=enabled, mode=mode, budget_krw=500000, max_positions=1))
        assert response.status_code == 200

    switch()
    return db, account, assignment, switch


@pytest.mark.parametrize("enabled,mode", [(True, "shadow"), (False, "live"), (True, "live")])
def test_assignment_retry_checks_master_switch(live, fake, enabled, mode):
    db, account, assignment, switch = live
    plan = plan_of(db, account, assignment_id=assignment.assignment_id, version_id=assignment.version_id)
    executor.control(db).halted = True
    intent = executor.new_intent(db, plan, "entry", 1, 50000)
    db.commit()
    assert executor.send(db, intent.intent_id) == "held" and not fake.placed
    switch(enabled, mode)
    db.clock["now"] += timedelta(seconds=60)
    executor.control(db).halted = False
    db.commit()
    executor.settle(db, account)
    if not enabled or mode != "live":
        assert not fake.placed
        db.refresh(intent)
        assert intent.status == "cancelled"
        switch()
    executor.settle(db, account)
    assert len(fake.placed) == int(enabled and mode == "live")


@pytest.fixture
def signals(live):
    db, account, assignment, switch = live
    cfg = db.scalar(select(DaytradeConfig))
    spec = runner.ActiveAssignmentSpec(assignment.assignment_id, account.account_id, assignment.version_id,
                                       "test_ws_latency", "test", 1, {}, 500000, 1, ["005930"])

    def make(kind):
        entry = kind == "entry"
        ev = SignalEvent(kind, "005930", "삼성전자", "or_breakout" if entry else "stop",
                         50000 if entry else 49000, 50000 if entry else 49000, 2, 1.5, 0)
        trace = latency.Trace(time.monotonic())
        trace.mark("signal")
        return dispatch.Signal(cfg.config_id, cfg.updated_at, cfg.mode, spec, ev, MONDAY.date(), 0.5, trace)

    return cfg, make("entry"), make("exit")


def engine():
    return OrBreakoutEngine({}, 500000, 1, [SymbolBaseline("005930", "삼성전자", 49000, 2, 100, None, True)])


def test_stop_before_partial_fill_then_restart(live, signals, fake):
    db, account, _, _ = live
    cfg, buy, sell = signals
    position = dispatch.execute(buy, None)
    assert position.qty == 0 and position.state == "entering"
    assert buy.trace.stages["signal"] <= buy.trace.stages["http_start_1"] <= buy.trace.stages["http_reply_1"]
    assert db.scalar(select(DaytradeEvent)).fill_price_krw is None
    position = dispatch.execute(sell, position.plan_id)
    assert position.exit_pending and len(fake.placed) == 1
    eng = engine()
    dispatch.restore(db, buy.spec, eng, buy.day)
    state = eng.states["005930"]
    assert state.state == "exiting" and state.confirmed_qty == 0
    fill(fake, fake.placed[0]["odno"], 1, 49900)
    jobs = dispatch.Dispatcher()
    for _ in range(2):
        asyncio.run(jobs.refresh([(buy.spec, eng)], buy.day))
    assert state.confirmed_qty == 1 and state.state == "exiting"
    assert len(fake.placed) == 2 and fake.placed[1]["ord_qty"] == "1"
    assert fake.placed[1]["sll_buy_dvsn_cd"] == "01"
    fill(fake, fake.placed[1]["odno"], 1, 49000)
    asyncio.run(jobs.refresh([(buy.spec, eng)], buy.day))
    assert state.state == "done" and state.confirmed_qty == 0 and len(fake.placed) == 2


def test_confirmed_buy_and_exit_do_not_sync_full_account(live, signals, fake):
    _, buy, sell = signals
    pos = dispatch.execute(buy, None)
    fill(fake, fake.placed[0]["odno"], 2, 49900)
    pos, = dispatch.positions(buy.spec.account_id, {pos.plan_id}, buy.day)
    eng = engine()
    st = eng.states["005930"]
    dispatch.update_state(st, pos)
    assert st.qty == 2 and st.entry_price == 49900 and st.stop_price == 49151.5
    fake.calls.clear()
    pos = dispatch.execute(sell, pos.plan_id)
    assert pos.state == "exiting" and pos.qty == 2
    assert len(fake.calls) == 1
    dispatch.execute(sell, pos.plan_id)
    assert len(fake.placed) == 2


def test_stop_withdraws_unsent_entry(live, signals, fake):
    db, account, _, _ = live
    _, buy, sell = signals
    executor.control(db).halted = True
    db.commit()
    pos = dispatch.execute(buy, None)
    assert dispatch.execute(sell, pos.plan_id).state == "closed"
    executor.control(db).halted = False
    db.commit()
    executor.settle(db, account)
    assert not fake.placed


def test_control_change_during_pacing(live, signals, fake, monkeypatch):
    db, _, _, switch = live
    _, buy, _ = signals

    def wait(scope, interval, recheck=None):
        assert recheck
        switch(False)
        switch()
        recheck()
        pytest.fail("old signal was allowed after restart")

    monkeypatch.setattr(pacing, "wait_turn", wait)
    dispatch.execute(buy, None)
    assert not fake.placed and db.scalar(select(OrderIntent.status)) == "cancelled"


def test_shared_pacing_skips_idle_time_and_separates_scopes(tmp_path, monkeypatch):
    clock = [20.0]
    monkeypatch.setattr(pacing, "Path", lambda path: tmp_path)
    monkeypatch.setattr(pacing, "time", SimpleNamespace(monotonic=lambda: clock[0],
                        sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds)))
    assert pacing.wait_turn("one", 0.35) == pacing.wait_turn("two", 0.35) == 0
    clock[0] += 0.1
    checked = []
    assert pacing.wait_turn("one", 0.35, lambda: checked.append(True)) == pytest.approx(0.25)
    clock[0] += 1
    assert pacing.wait_turn("one", 0.35) == 0 and checked == [True]


def test_account_pool_isolation(monkeypatch):
    monkeypatch.setattr(brokers, "transport", None)
    monkeypatch.setattr(brokers, "_pools", {})
    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kwargs: httpx.MockTransport(lambda request: httpx.Response(200)))
    first = brokers.client("kis", "real", account_id=1)
    again = brokers.client("kis", "real", account_id=1)
    assert first is not again and first.http._transport is again.http._transport
    assert first.secret is not again.secret
    for broker, env, account in [("kis", "real", 2), ("kis", "paper", 1), ("kiwoom", "real", 1)]:
        assert brokers.client(broker, env, account_id=account).http._transport is not first.http._transport


def test_ticks_while_order_is_blocked(signals, monkeypatch):
    cfg, buy, sell = signals
    eng = engine()
    entered = threading.Event()
    release = threading.Event()
    order = []
    ticks = []

    def execute(job, plan_id):
        order.append((job.event.kind, plan_id))
        if job.event.kind == "entry":
            entered.set()
            release.wait(3)
        return dispatch.Position(41, "holding", 2, 50000, 50000, 1.5, 0, job.event.kind == "exit")

    def on_tick(tick, at):
        ticks.append(tick.index)
        return {0: [buy.event], 1000: [sell.event]}.get(tick.index, [])

    async def stream():
        for index in range(1001):
            if index == 1:
                assert await asyncio.to_thread(entered.wait, 2)
            yield SimpleNamespace(symbol="005930", recv_monotonic=time.monotonic(), index=index)
        assert order == [("entry", None)]
        release.set()

    monkeypatch.setattr(dispatch, "execute", execute)
    monkeypatch.setattr(runner, "now", lambda: MONDAY)
    monkeypatch.setattr(eng, "on_tick", on_tick)
    client = SimpleNamespace(ticks=stream)
    asyncio.run(runner._stream(client, cfg, [(buy.spec, eng)], buy.day, buy.spec.symbols, ()))
    assert ticks == list(range(1001))
    assert order == [("entry", None), ("exit", 41)]
    assert eng.states["005930"].state == "exiting"


def test_priority_withdrawal_and_overload(signals, monkeypatch):
    cfg, buy, sell = signals
    calls = []

    def execute(job, plan_id):
        calls.append(job.event.kind)

    monkeypatch.setattr(dispatch, "execute", execute)

    async def run():
        jobs = dispatch.Dispatcher()

        def submit(eng, signal):
            jobs.submit(cfg, signal.spec, eng, signal.event, signal.day, time.monotonic())

        cancelled = engine()
        submit(cancelled, buy)
        submit(cancelled, sell)
        assert cancelled.states["005930"].skip_reason == "entry_withdrawn"
        for _ in range(40):
            submit(engine(), buy)
        excess = engine()
        submit(excess, buy)
        assert excess.states["005930"].skip_reason == "dispatch_overload"
        submit(engine(), sell)
        await jobs.tasks[buy.spec.account_id]
        await jobs.close()

    asyncio.run(run())
    assert calls == ["exit"] + ["entry"] * 40


def test_lost_receipt_recovered_before_entries(signals, fake):
    _, buy, _ = signals
    fake.order_mode = "lost"
    pos = dispatch.execute(buy, None)
    fill(fake, fake.placed[0]["odno"], 2, 49900)
    eng = engine()
    assert not dispatch.recover([(buy.spec, eng)], buy.day)
    st = eng.states["005930"]
    assert st.plan_id == pos.plan_id and st.confirmed_qty == 2
    assert st.state == "holding" and len(fake.placed) == 1


def test_unresolved_receipt_blocks_entries(signals, fake):
    cfg, buy, _ = signals
    fake.order_mode = "timeout"
    dispatch.execute(buy, None)
    blocked = dispatch.recover([(buy.spec, engine())], buy.day)
    assert blocked == {buy.spec.account_id}
    eng = engine()
    dispatch.Dispatcher(blocked).submit(cfg, buy.spec, eng, buy.event, buy.day, time.monotonic())
    assert eng.states["005930"].skip_reason == "awaiting_reconcile"
    assert not fake.placed


def test_exit_during_entry_pacing_is_saved_and_withdraws_buy(live, signals, fake, monkeypatch):
    db, _, _, _ = live
    _, buy, sell = signals

    def wait(scope, interval, recheck=None):
        assert dispatch._reserve_exit(sell, None)
        recheck()
        pytest.fail("withdrawn buy reached HTTP")

    monkeypatch.setattr(pacing, "wait_turn", wait)
    assert dispatch.execute(buy, None).state == "closed"
    assert list(db.scalars(select(OrderIntent.status))) == ["cancelled", "cancelled"]
    assert not fake.placed


def test_shadow_and_expired_signals_never_call_broker(live, signals, fake):
    db, _, _, _ = live
    _, buy, _ = signals
    dispatch.execute(replace(buy, mode="shadow"), None)
    buy.trace.origin -= 121
    dispatch.execute(buy, None)
    simulated, expired = db.scalars(select(DaytradeEvent).order_by(DaytradeEvent.event_id)).all()
    assert simulated.fill_price_krw == 50000 and simulated.mode == "shadow"
    assert expired.reason == "entry_expired" and not fake.placed
    assert db.scalar(select(OrderIntent)) is None


def test_daytrade_off_does_not_block_confirmed_exit(live, signals, fake):
    _, _, _, switch = live
    _, buy, sell = signals
    pos = dispatch.execute(buy, None)
    fill(fake, fake.placed[0]["odno"], 2, 50000)
    dispatch.positions(buy.spec.account_id, {pos.plan_id}, buy.day)
    switch(False)
    assert dispatch.execute(sell, pos.plan_id).state == "exiting"
    assert len(fake.placed) == 2


def test_busy_retry_rechecks_control(live, signals, fake, monkeypatch):
    _, _, _, switch = live
    _, buy, _ = signals
    fake.kis_busy = 1
    from app.brokers import kis
    monkeypatch.setattr(kis, "time", SimpleNamespace(sleep=lambda seconds: switch(True, "shadow")))
    assert dispatch.execute(buy, None).state == "closed"
    assert buy.trace.attempts == 1 and not fake.placed


def test_pacing_io_failure_does_not_allow_request(tmp_path, monkeypatch):
    monkeypatch.setattr(pacing, "Path", lambda path: tmp_path)
    assert pacing.wait_turn("test", 0.35) == 0
    file, = tmp_path.glob("*/*")
    file.write_bytes(b"nan")
    with pytest.raises(brokers.BrokerError, match="pacing unavailable"):
        pacing.wait_turn("test", 0.35)


def test_sell_rejection_does_not_repeat_on_each_tick(signals, fake):
    cfg, buy, sell = signals
    pos = dispatch.execute(buy, None)
    fill(fake, fake.placed[0]["odno"], 2, 50000)
    pos, = dispatch.positions(buy.spec.account_id, {pos.plan_id}, buy.day)
    eng = engine()
    dispatch.update_state(eng.states["005930"], pos)
    fake.order_mode = "reject"
    fake.calls.clear()

    async def run():
        jobs = dispatch.Dispatcher()
        jobs.submit(cfg, sell.spec, eng, sell.event, sell.day, time.monotonic())
        await jobs.tasks[buy.spec.account_id]
        for _ in range(50):
            jobs.submit(cfg, sell.spec, eng, sell.event, sell.day, time.monotonic())
        await jobs.close()

    asyncio.run(run())
    assert len(fake.calls) == 1
    assert eng.states["005930"].confirmed_qty == 2
