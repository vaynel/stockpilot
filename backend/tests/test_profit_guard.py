"""Stepped profit-preservation guard: custom sell_pct math, partial exit watcher flow, and REST API."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import AccountSnapshot, OrderIntent, PositionSnapshot, TradePlan
from app.strategy import common as sb
from app.trading import executor, watcher
from tests.test_accounts import KIS
from tests.test_backtest import flat_day
from tests.test_trading import MONDAY, desk, fill  # noqa: F401
from tests.test_watcher import Bars, at


def test_profit_guard_levels_and_partial_sell_qty():
    guard = {
        "steps": [
            {"trigger_pct": 1.5, "floor_pct": 0.5, "sell_pct": 100, "done": False},
            {"trigger_pct": 3.0, "floor_pct": 1.5, "sell_pct": 50, "done": False},
            {"trigger_pct": 5.0, "floor_pct": 3.0, "sell_pct": 40, "done": False},
        ],
        "trail_activate_pct": 10.0,
        "trail_pct": 4.0,
        "trail_sell_pct": 100,
    }
    # Below +1.5%: inactive, next trigger at 10,150.
    flr, idx, sp, nxt = sb.profit_guard_levels(10_000, 10_100, guard)
    assert flr is None and idx is None and abs(nxt - 10_150) < 1e-6

    # Reached +3.5% (10,350): highest active floor is step 1 (10,150, sell 50%), next trigger is 10,500.
    flr, idx, sp, nxt = sb.profit_guard_levels(10_000, 10_350, guard)
    assert idx == 1 and abs(flr - 10_150) < 1e-6 and sp == 50.0 and abs(nxt - 10_500) < 1e-6
    assert sb.profit_guard_signal(10_000, 10_350, 10_200, guard, 10) is None
    sig = sb.profit_guard_signal(10_000, 10_350, 10_140, guard, 10)
    assert sig is not None and sig[0] == pytest.approx(10_150.0) and sig[1:] == (5, 1)
    # 1 share left -> always protects at least 1 share even when sell_pct < 100.
    sig1 = sb.profit_guard_signal(10_000, 10_350, 10_140, guard, 1)
    assert sig1 is not None and sig1[0] == pytest.approx(10_150.0) and sig1[1:] == (1, 1)

    # After step 1 is consumed, step 0 (10,050, 100%) protects the remaining shares.
    guard["steps"][1]["done"] = True
    assert sb.profit_guard_signal(10_000, 10_350, 10_140, guard, 5) is None
    sig0 = sb.profit_guard_signal(10_000, 10_350, 10_040, guard, 5)
    assert sig0 is not None and sig0[0] == pytest.approx(10_050.0) and sig0[1:] == (5, 0)

    # Top trailing tier (+10% -> -4% from peak 12,000 = 11,520) beats lower steps.
    sigt = sb.profit_guard_signal(10_000, 12_000, 11_500, guard, 5)
    assert sigt is not None and sigt[0] == pytest.approx(11_520.0) and sigt[1:] == (5, -1)


def test_watcher_executes_stepped_partial_sell_and_keeps_remaining_shares(desk, fake):
    db, account = desk
    guard = {
        "steps": [
            {"trigger_pct": 1.5, "floor_pct": 0.5, "sell_pct": 100, "done": False},
            {"trigger_pct": 3.0, "floor_pct": 1.5, "sell_pct": 50, "done": False},
        ],
        "trail_activate_pct": 10.0,
        "trail_pct": 4.0,
        "trail_sell_pct": 100,
        "trail_done": False,
    }
    plan = TradePlan(
        account_id=account.account_id, trade_date=MONDAY.date(), symbol="005930", name="삼성전자",
        state="holding", budget_krw=100_000, stop_pct=0, trail_pct=0, hold_days=0,
        held_qty=10, avg_entry_krw=10_000, highest_krw=10_350, bought_krw=100_000, profit_guard=guard,
    )
    db.add(plan)
    db.commit()

    # 1) Pulls back to 10,140 -> triggers step 1 (50% = 5 shares), marks step 1 done.
    day = flat_day(MONDAY.date(), price=10_200)
    day.low[20], day.close[20] = 10_140, 10_145
    # Pausing exits still observes prices, without consuming a tier or queueing a sell.
    account.auto_sell_enabled = False
    db.commit()
    watcher.advance(db, plan, Bars(day), at("09:21"))
    assert db.scalar(select(OrderIntent.intent_id).where(OrderIntent.plan_id == plan.plan_id)) is None
    assert plan.profit_guard["steps"][1]["done"] is False
    account.auto_sell_enabled = True
    db.commit()
    day.low[21], day.close[21] = 10_140, 10_145
    watcher.advance(db, plan, Bars(day), at("09:22"))
    out1 = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == "exit"))
    assert plan.state == "exiting" and out1 is not None and out1.qty == 5 and out1.reason == "trail"
    assert plan.profit_guard["steps"][1]["done"] is True and plan.profit_guard["steps"][0]["done"] is False
    assert out1.why == "수익 보전 2단계, 평단 대비 +3%에 닿은 뒤 +1.5% 선 10,150원 아래로 내려옴, 보유의 50% 매도 (직접 산 주식)"

    # 2) Broker fills 5 shares -> plan returns to 'holding' with 5 shares left!
    fill(fake, out1.broker_order_no, 5, 10_140)
    executor.settle(db, account, sending=False)
    db.refresh(plan)
    assert plan.state == "holding" and plan.held_qty == 5

    # 3) At 15:25 closing time (hold_days=0), holding guard does NOT force a time exit.
    day.low[384], day.close[384] = 10_120, 10_120
    watcher.advance(db, plan, Bars(day), at("15:25"))
    assert plan.state == "holding" and plan.held_qty == 5

    # 4) Next day drops below step 0 (+0.5% = 10,050) -> sells remaining 5 shares (100%).
    tue = flat_day((MONDAY + timedelta(days=1)).date(), price=10_040)
    watcher.advance(db, plan, Bars(tue), at("09:11") + timedelta(days=1))
    intents = db.scalars(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == "exit").order_by(OrderIntent.intent_id)).all()
    assert len(intents) == 2 and intents[1].qty == 5 and plan.profit_guard["steps"][0]["done"] is True


def test_profit_guard_api_crud_validation_and_chart_sell_line(signed_in, fake):
    from app.auth import now
    from app.db import session_factory

    account_id = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    with session_factory()() as db:
        snap = AccountSnapshot(account_id=int(account_id), as_of=now() + timedelta(seconds=5), cash_krw=Decimal("1000000"), equity_krw=Decimal("2000000"), buying_power_krw=Decimal("1000000"))
        snap.positions.append(PositionSnapshot(
            symbol="009150", name="삼성전기", position_qty=9, sellable_qty=9,
            avg_price_krw=Decimal("1000000"), price_krw=Decimal("1035000"),
            value_krw=Decimal("9315000"), valuation_pnl_krw=Decimal("315000"),
        ))
        db.add(snap)
        db.commit()

    # Invalid step (floor >= trigger) -> 422
    bad = signed_in.put(f"/api/trading/guards/{account_id}/009150", json={
        "steps": [{"trigger_pct": 2.0, "floor_pct": 2.0, "sell_pct": 50}],
    })
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_guard_steps"

    # Unheld stock -> 404
    missing = signed_in.put(f"/api/trading/guards/{account_id}/999999", json={
        "steps": [{"trigger_pct": 2.0, "floor_pct": 0.5, "sell_pct": 100}],
    })
    assert missing.status_code == 404 and missing.json()["code"] == "position_not_found"

    # Valid stepped guard with custom sell_pct (50% at +3% -> +1.5%, 100% at +1.5% -> +0.5%)
    created = signed_in.put(f"/api/trading/guards/{account_id}/009150", json={
        "steps": [
            {"trigger_pct": 1.5, "floor_pct": 0.5, "sell_pct": 100},
            {"trigger_pct": 3.0, "floor_pct": 1.5, "sell_pct": 50},
            {"trigger_pct": 5.0, "floor_pct": 3.0, "sell_pct": 50},
        ],
        "trail_activate_pct": 10.0,
        "trail_pct": 4.0,
        "trail_sell_pct": 100,
        "stop_pct": 0.0,
    })
    assert created.status_code == 200
    body = created.json()
    assert body["symbol"] == "009150" and body["held_qty"] == 9
    # Current price 1,035,000 (+3.5%) activates step 1 (1,015,000, sell 50%), next trigger 1,050,000.
    assert abs(body["active_floor_krw"] - 1_015_000) < 1
    assert body["active_sell_pct"] == 50.0
    assert abs(body["next_trigger_krw"] - 1_050_000) < 1

    # List guards returns it
    listed = signed_in.get("/api/trading/guards?symbol=009150").json()["guards"]
    assert len(listed) == 1 and listed[0]["plan_id"] == body["plan_id"]

    # Holding history sell_lines includes the active profit guard floor line
    hist = signed_in.get("/api/positions/009150/history").json()
    assert any(line["strategy"] == "계단식 수익 보전" and abs(float(line["price"]) - 1_015_000) < 1 for line in hist["sell_lines"])

    # Disable guard -> 204 and gone from active list
    deleted = signed_in.delete(f"/api/trading/guards/{account_id}/009150")
    assert deleted.status_code == 204
    assert signed_in.get("/api/trading/guards?symbol=009150").json()["guards"] == []


def _strategy_version(db) -> int:
    from app.models import Strategy, StrategyVersion

    strategy = db.scalar(select(Strategy).where(Strategy.key == "guard_join_test")) or Strategy(key="guard_join_test", name="보전 합류 시험")
    if strategy.strategy_id is None:
        strategy.versions.append(StrategyVersion(version_no=1, params={}))
        db.add(strategy)
        db.commit()
    return strategy.versions[0].version_id


def test_guard_on_a_stock_a_strategy_holds_joins_that_plan(signed_in, fake):
    """Reported 2026-12-10: a guard set on shares a strategy had bought made a second plan for the same shares. One
    plan sold them, the other still counted them, and the balance check showed the plans holding twice the shares."""
    from app.auth import now
    from app.db import session_factory

    account_id = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    with session_factory()() as db:
        snap = AccountSnapshot(account_id=int(account_id), as_of=now() + timedelta(seconds=5), cash_krw=Decimal("1000000"), equity_krw=Decimal("1300000"), buying_power_krw=Decimal("1000000"))
        snap.positions.append(PositionSnapshot(symbol="035720", name="카카오", position_qty=8, sellable_qty=8, avg_price_krw=Decimal("31000"),
                                               price_krw=Decimal("31200"), value_krw=Decimal("249600"), valuation_pnl_krw=Decimal("1600")))
        db.add(snap)
        held = TradePlan(account_id=int(account_id), version_id=_strategy_version(db), trade_date=now().date(), symbol="035720", name="카카오", state="holding",
                         budget_krw=248_000, stop_pct=7, trail_pct=15, hold_days=10, held_qty=8, avg_entry_krw=31_000, highest_krw=31_500, bought_krw=248_000)
        db.add(held)
        db.commit()
        plan_id = held.plan_id

    guard = {"steps": [{"trigger_pct": 1.5, "floor_pct": 0.5, "sell_pct": 100}], "trail_activate_pct": 10.0, "trail_pct": 4.0, "stop_pct": 0.0}
    body = signed_in.put(f"/api/trading/guards/{account_id}/035720", json=guard).json()
    assert body["plan_id"] == str(plan_id) and body["held_qty"] == 8 and body["stop_pct"] == 7
    with session_factory()() as db:
        open_plans = db.scalars(select(TradePlan).where(TradePlan.symbol == "035720", TradePlan.state.in_(executor.OPEN_STATES))).all()
        assert [p.plan_id for p in open_plans] == [plan_id]
    # The balance check counts the shares once.
    rows = [h for a in signed_in.get("/api/trading/reconciliation").json()["accounts"] for h in a["holdings"] if h["symbol"] == "035720"]
    assert rows and rows[0]["status"] == "match"

    # A stop asked for with the guard replaces the plan's stop; removing the guard gives the plan its own stop back.
    assert signed_in.put(f"/api/trading/guards/{account_id}/035720", json={**guard, "stop_pct": 3.0}).json()["stop_pct"] == 3
    assert signed_in.delete(f"/api/trading/guards/{account_id}/035720").status_code == 204
    with session_factory()() as db:
        plan = db.get(TradePlan, plan_id)
        assert plan.state == "holding" and plan.held_qty == 8 and plan.profit_guard is None and plan.stop_pct == 7


def test_strategy_plan_with_a_guard_keeps_its_closing_day(desk, fake):
    db, account = desk
    plan = TradePlan(account_id=account.account_id, version_id=_strategy_version(db), trade_date=MONDAY.date(), symbol="005930", name="삼성전자",
                     state="holding", budget_krw=100_000, stop_pct=7, trail_pct=15, hold_days=0, held_qty=10, avg_entry_krw=10_000, highest_krw=10_000,
                     bought_krw=100_000, profit_guard={"steps": [{"trigger_pct": 3.0, "floor_pct": 1.0, "sell_pct": 100, "done": False}],
                                                       "trail_activate_pct": 0, "trail_pct": 0, "trail_sell_pct": 100, "trail_done": False})
    db.add(plan)
    db.commit()
    # No floor is reached, but the strategy's last day has come: the closing time sells, as it would without the guard.
    day = flat_day(MONDAY.date(), price=10_050)
    watcher.advance(db, plan, Bars(day), at("15:21"))
    out = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == "exit"))
    assert out is not None and out.reason == "time" and out.qty == 10


def _own_snapshot(db, account_id, qty, avg):
    from app.auth import now
    snap = AccountSnapshot(account_id=account_id, as_of=now() + timedelta(seconds=5), cash_krw=Decimal("1000000"), equity_krw=Decimal("2000000"), buying_power_krw=Decimal("1000000"))
    snap.positions.append(PositionSnapshot(symbol="161890", name="한국콜마", position_qty=qty, sellable_qty=qty, avg_price_krw=Decimal(avg),
                                           price_krw=Decimal("140000"), value_krw=Decimal(140000 * qty), valuation_pnl_krw=Decimal("0")))
    db.add(snap)
    db.commit()


def test_guard_on_own_shares_follows_shares_bought_by_hand_later(signed_in, fake):
    # The investor guards 8 shares bought in the broker's app, then buys 26 more there. The guard covers all 34.
    from app.db import session_factory
    from app.models import Account

    account_id = int(signed_in.post("/api/accounts", json=KIS).json()["account_id"])
    with session_factory()() as db:
        _own_snapshot(db, account_id, 8, "135900")
    created = signed_in.put(f"/api/trading/guards/{account_id}/161890", json={"steps": [{"trigger_pct": 1.5, "floor_pct": 0.5, "sell_pct": 100}]})
    assert created.status_code == 200 and created.json()["held_qty"] == 8
    with session_factory()() as db:
        _own_snapshot(db, account_id, 34, "138000")
        executor.follow_own_holdings(db, db.get(Account, account_id))
        plan = db.get(TradePlan, int(created.json()["plan_id"]))
        assert plan.held_qty == 34 and plan.avg_entry_krw == Decimal("138000")
    check = signed_in.get(f"/api/trading/reconciliation?account_id={account_id}").json()
    assert check["mismatched"] == 0 and check["accounts"][0]["holdings"][0]["status"] == "match"

    # Sold by hand down to nothing: the guard has nothing left to protect and ends.
    from app.auth import now
    with session_factory()() as db:
        db.add(AccountSnapshot(account_id=account_id, as_of=now() + timedelta(seconds=10), cash_krw=Decimal("1000000"), equity_krw=Decimal("1000000")))
        db.commit()
        executor.follow_own_holdings(db, db.get(Account, account_id))
        plan = db.get(TradePlan, int(created.json()["plan_id"]))
        assert plan.state == "closed" and plan.held_qty == 0
