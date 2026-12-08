"""The watcher moves plans by finished minutes: entry on a signal, exit by trail, stop and closing time, withdrawal of slow orders."""
from datetime import datetime, timedelta

from sqlalchemy import select

from app.backtest import service
from app.models import AccountTradingSetting, OrderIntent, Strategy, TradePlan
from app.trading import executor, watcher
from tests.test_backtest import breakout_day, flat_day, history
from tests.test_trading import KST, MONDAY, desk, fill  # noqa: F401  desk is a fixture


class Bars:
    """Stands in for the watcher's feed: one stock with the breakout day of the backtest tests."""

    def __init__(self, day):
        self.day = day

    def bars_of(self, symbol):
        return self.day

    def history(self, symbol):
        return history(end=MONDAY.date())


def at(clock: str) -> datetime:
    return datetime.fromisoformat(f"2026-11-30T{clock}:05").replace(tzinfo=KST)


def waiting_plan(db, account, key="example_high", budget=1_000_000):
    service.ensure_strategies(db)
    version = db.scalar(select(Strategy).where(Strategy.key == key)).versions[0]
    plan = TradePlan(account_id=account.account_id, version_id=version.version_id, trade_date=MONDAY.date(), symbol="005930", name="삼성전자", budget_krw=budget, stop_pct=4, trail_pct=3)
    db.add(plan)
    db.commit()
    return plan


def test_plan_enters_on_the_signal_and_leaves_by_the_trailing_stop(desk, fake):
    db, account = desk
    day = breakout_day(MONDAY.date())      # passes yesterday's high of 10,200 at the close of 09:21
    plan = waiting_plan(db, account, budget=500_000)
    feed = Bars(day)
    watcher.advance(db, plan, feed, at("09:21"))           # the last finished minute is 09:20: no signal yet
    assert plan.state == "waiting" and fake.placed == []
    watcher.advance(db, plan, feed, at("09:22"))
    # 9 shares: 3,750 of risk over 4% of 10,210. The limit is half a percent above the last price, on the price step.
    assert plan.state == "entering" and (fake.placed[0]["ord_qty"], fake.placed[0]["ord_unpr"]) == ("9", "10260")
    assert (plan.line_price_krw, plan.chase_limit_krw) == (10_200, 10_400)
    watcher.advance(db, plan, feed, at("09:23"))            # the signal is not acted on twice
    assert len(fake.placed) == 1
    fill(fake, "0000000001", 9, 10_220)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.held_qty, plan.highest_krw) == ("holding", 9, 10_220)
    # The price climbs to 10,600 by 10:00 and the plan follows its high. Then a minute dips to 10,250, more than 3% under it.
    watcher.advance(db, plan, feed, at("10:01"))
    assert plan.state == "holding" and plan.highest_krw == 10_600
    day.low[70], day.close[70] = 10_250, 10_300
    watcher.advance(db, plan, feed, at("10:11"))
    out = db.scalar(select(OrderIntent).where(OrderIntent.purpose == "exit"))
    assert (plan.state, out.reason, out.qty, fake.placed[1]["ord_unpr"]) == ("exiting", "trail", 9, "10090")   # 2% under 10,300, on the price step
    fill(fake, "0000000002", 9, 10_290)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.close_reason, plan.sold_krw - plan.bought_krw) == ("closed", "trail", 9 * 70)


def test_closing_time_and_fixed_stop(desk, fake):
    db, account = desk
    day = flat_day(MONDAY.date(), price=10_000)
    feed = Bars(day)
    held = TradePlan(account_id=account.account_id, trade_date=MONDAY.date(), symbol="005930", budget_krw=1_000_000, stop_pct=4, trail_pct=9, state="holding", held_qty=10,
                     avg_entry_krw=10_000, highest_krw=10_000, bought_krw=100_000)
    db.add(held)
    db.commit()
    watcher.advance(db, held, feed, at("11:00"))
    assert held.state == "holding" and fake.placed == []
    day.low[130] = 9_590                                    # 4% under the entry price inside 11:10
    db.clock["now"] = at("11:11")
    watcher.advance(db, held, feed, at("11:11"))
    assert db.scalar(select(OrderIntent.reason)) == "stop" and held.state == "exiting"
    # The order does not fill. After a minute it is withdrawn, and the plan holds again to be priced anew.
    watcher.advance(db, held, feed, db.clock["now"] + timedelta(seconds=30))
    assert fake.placed[0]["cncl_yn"] == "N"
    db.clock["now"] += timedelta(seconds=90)
    watcher.advance(db, held, feed, db.clock["now"])
    assert fake.placed[0]["cncl_yn"] == "Y"
    executor.settle(db, account)
    db.refresh(held)
    assert held.state == "holding" and held.held_qty == 10
    day.low[130] = 10_000
    watcher.advance(db, held, feed, at("15:20"))
    assert [i.reason for i in db.scalars(select(OrderIntent).order_by(OrderIntent.intent_id))] == ["stop", "time"]


def test_waiting_plan_expires_and_entry_order_is_withdrawn_when_slow(desk, fake):
    db, account = desk
    quiet = waiting_plan(db, account)
    watcher.advance(db, quiet, Bars(flat_day(MONDAY.date())), at("14:32"))     # after entry_until with no signal
    assert (quiet.state, quiet.close_reason) == ("closed", "expired")
    plan = waiting_plan(db, account)
    feed = Bars(breakout_day(MONDAY.date()))
    watcher.advance(db, plan, feed, at("09:22"))
    assert plan.state == "entering"
    db.clock["now"] += timedelta(minutes=3)
    watcher.advance(db, plan, feed, db.clock["now"])
    assert fake.placed[0]["cncl_yn"] == "Y"
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.close_reason) == ("closed", "unfilled")


def test_signal_with_the_switches_off_sends_nothing(desk, fake):
    db, account = desk
    db.get(AccountTradingSetting, account.account_id).auto_enabled = False
    db.commit()
    plan = waiting_plan(db, account)
    watcher.advance(db, plan, Bars(breakout_day(MONDAY.date())), at("09:22"))
    held = db.scalar(select(OrderIntent))
    assert (plan.state, held.status, held.hold_reason) == ("waiting", "held", "account_off") and fake.placed == []
    # A price that has run past the chase limit ends the plan without an order.
    late = breakout_day(MONDAY.date())
    late.close[21] = 10_500
    other = TradePlan(account_id=account.account_id, version_id=plan.version_id, trade_date=MONDAY.date(), symbol="000660", budget_krw=1_000_000, stop_pct=4, trail_pct=3)
    db.add(other)
    db.commit()
    watcher.advance(db, other, Bars(late), at("09:22"))
    assert (other.state, other.close_reason) == ("closed", "chase") and fake.placed == []


def test_watcher_applies_breakeven_and_step2_profit_lock(desk, fake):
    from app.models import StrategyVersion

    db, account = desk
    service.ensure_strategies(db)
    strategy = db.scalar(select(Strategy).where(Strategy.key == "example_high"))
    version = StrategyVersion(
        strategy_id=strategy.strategy_id,
        version_no=99,
        params={"be_activate_pct": 3.0, "step2_activate_pct": 10.0, "step2_trail_pct": 4.0},
        status="passed",
    )
    db.add(version)
    db.flush()
    day = flat_day(MONDAY.date(), price=10_000)
    # 1) Reaches +3.5% at 09:20, then falls back to 10,000 at 09:30 -> triggers breakeven ('trail') exit.
    held_be = TradePlan(
        account_id=account.account_id, version_id=version.version_id, trade_date=MONDAY.date(), symbol="005930",
        budget_krw=1_000_000, stop_pct=5, trail_pct=0, state="holding", held_qty=10,
        avg_entry_krw=10_000, highest_krw=10_350, bought_krw=100_000,
    )
    db.add(held_be)
    db.commit()
    day.low[30], day.close[30] = 10_000, 10_010
    watcher.advance(db, held_be, Bars(day), at("09:31"))
    out = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == held_be.plan_id, OrderIntent.purpose == "exit"))
    assert held_be.state == "exiting" and out is not None and out.reason == "trail"

    # 2) Reaches +12% (11,200), then dips to 10,700 (below 11,200 * 0.96 = 10,752) -> triggers step-2 ('trail') exit.
    executor.close(db, held_be, "trail")
    db.commit()
    day2 = flat_day(MONDAY.date(), price=10_900)
    held_s2 = TradePlan(
        account_id=account.account_id, version_id=version.version_id, trade_date=MONDAY.date(), symbol="005930",
        budget_krw=1_000_000, stop_pct=5, trail_pct=0, state="holding", held_qty=10,
        avg_entry_krw=10_000, highest_krw=11_200, bought_krw=100_000,
    )
    db.add(held_s2)
    db.commit()
    day2.low[40], day2.close[40] = 10_700, 10_720
    watcher.advance(db, held_s2, Bars(day2), at("09:41"))
    out2 = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == held_s2.plan_id, OrderIntent.purpose == "exit"))
    assert held_s2.state == "exiting" and out2 is not None and out2.reason == "trail"


def test_watcher_exits_early_when_regime_turns_off(desk, monkeypatch):
    from dataclasses import dataclass
    from datetime import timedelta
    from types import SimpleNamespace
    from app.backtest import service
    from app.models import OrderIntent, Strategy, StrategyVersion

    db, account = desk
    tuesday = MONDAY + timedelta(days=1)

    @dataclass
    class _P:
        entry_from: str = "09:05"

    state = {"ok": True}
    stub = SimpleNamespace(
        KEY="test_regime_stub",
        MARKET_SYMBOL="069500",
        EXIT_ON_MARKET_OFF=True,
        Params=_P,
        market_days=lambda p: 5,
        market_ok=lambda hist, p: state["ok"],
    )
    monkeypatch.setitem(service.STRATEGIES, "test_regime_stub", stub)

    strat = Strategy(key="test_regime_stub", name="테스트 국면", description="stub")
    ver = StrategyVersion(version_no=1, params={}, status="passed")
    strat.versions.append(ver)
    db.add(strat)
    db.flush()

    held = TradePlan(
        account_id=account.account_id, version_id=ver.version_id, trade_date=MONDAY.date(), symbol="005930",
        budget_krw=1_000_000, stop_pct=3, trail_pct=10, hold_days=20, state="holding", held_qty=5,
        avg_entry_krw=100_000, highest_krw=100_500, bought_krw=500_000,
    )
    db.add(held)
    db.commit()

    day = flat_day(tuesday.date(), price=100_500)
    tue_0905 = at("09:05") + timedelta(days=1)
    tue_0906 = at("09:06") + timedelta(days=1)
    # 1) Regime still active (ok=True) -> keeps holding at 09:05.
    watcher.advance(db, held, Bars(day), tue_0905)
    assert held.state == "holding"
    # 2) Regime recovered (ok=False) -> immediately triggers time exit at 09:06.
    state["ok"] = False
    watcher.advance(db, held, Bars(day), tue_0906)
    out = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == held.plan_id, OrderIntent.purpose == "exit"))
    assert held.state == "exiting" and out is not None and out.reason == "time"


def test_watcher_exits_early_when_asset_trend_breaks(desk, monkeypatch):
    from dataclasses import dataclass
    from datetime import timedelta
    from types import SimpleNamespace
    from app.backtest import service
    from app.models import OrderIntent, Strategy, StrategyVersion

    db, account = desk
    tuesday = MONDAY + timedelta(days=1)

    @dataclass
    class _P:
        entry_from: str = "09:05"

    state = {"broke": False}
    stub = SimpleNamespace(
        KEY="test_asset_exit_stub",
        Params=_P,
        exit_early=lambda hist, p: state["broke"],
    )
    monkeypatch.setitem(service.STRATEGIES, "test_asset_exit_stub", stub)

    strat = Strategy(key="test_asset_exit_stub", name="테스트 자산이탈", description="stub")
    ver = StrategyVersion(version_no=1, params={}, status="passed")
    strat.versions.append(ver)
    db.add(strat)
    db.flush()

    held = TradePlan(
        account_id=account.account_id, version_id=ver.version_id, trade_date=MONDAY.date(), symbol="005930",
        budget_krw=1_000_000, stop_pct=5, trail_pct=15, hold_days=10, state="holding", held_qty=5,
        avg_entry_krw=100_000, highest_krw=101_000, bought_krw=500_000,
    )
    db.add(held)
    db.commit()

    day = flat_day(tuesday.date(), price=99_000)
    tue_0905 = at("09:05") + timedelta(days=1)
    tue_0906 = at("09:06") + timedelta(days=1)
    watcher.advance(db, held, Bars(day), tue_0905)
    assert held.state == "holding"
    state["broke"] = True
    watcher.advance(db, held, Bars(day), tue_0906)
    out = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == held.plan_id, OrderIntent.purpose == "exit"))
    assert held.state == "exiting" and out is not None and out.reason == "time"
