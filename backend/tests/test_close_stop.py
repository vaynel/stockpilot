from datetime import timedelta

from sqlalchemy import select

from app.models import AccountDaily, AccountSnapshot, OrderIntent, PositionDaily, PositionSnapshot, TradePlan
from app.trading import executor, watcher
from tests.test_backtest import flat_day
from tests.test_trading import MONDAY, desk, fill  # noqa: F401
from tests.test_watcher import Bars


def snapshot(db, account, moment, qty):
    snap = AccountSnapshot(account_id=account.account_id, as_of=moment, cash_krw=100000, equity_krw=500000)
    snap.positions.append(PositionSnapshot(symbol="005930", name="예시", position_qty=qty, sellable_qty=qty,
        avg_price_krw=10000, price_krw=9000, value_krw=qty * 9000, valuation_pnl_krw=-qty * 1000))
    db.add(snap)
    db.commit()


def close(db, account, moment, qty, price):
    day = moment.date()
    db.merge(AccountDaily(account_id=account.account_id, trade_date=day, as_of=moment, equity_krw=500000))
    db.merge(PositionDaily(account_id=account.account_id, trade_date=day, symbol="005930", position_qty=qty,
        avg_price_krw=10000, value_krw=qty * price, close_price_krw=price, valuation_pnl_krw=qty*(price-10000)))
    db.commit()


def test_live_stop_sells_once_then_rearms_after_recovery(desk, signed_in, fake, monkeypatch):
    db, account = desk
    friday = MONDAY - timedelta(days=3)
    path = f"/api/trading/close-stops/{account.account_id}/005930"
    monkeypatch.setattr("app.routers.trading.now", lambda: friday)
    assert signed_in.get(path).json()["enabled"] is False
    snapshot(db, account, MONDAY + timedelta(seconds=1), 10)
    payload = {"enabled": True, "loss_pct": 8, "sell_pct": 50}
    assert signed_in.put(path, json=payload).json()["enabled"]
    assert signed_in.put(path, json=payload).status_code == 200
    close(db, account, friday.replace(hour=18), 11, 9000)
    plan = db.scalar(select(TradePlan).where(TradePlan.account_id == account.account_id))
    from app.routers.trading import schedule
    assert schedule(db, plan, None)["exit_day"] is None
    record = signed_in.get(f"/api/trading/plans/{plan.plan_id}")
    assert record.status_code == 200 and record.json()["close_stop_sell_pct"] == 50
    bars = Bars(flat_day(MONDAY.date(), price=9000))
    account.auto_sell_enabled = False
    db.commit()
    watcher.advance(db, plan, bars, MONDAY)
    assert not fake.placed
    account.auto_sell_enabled = True
    db.commit()
    watcher.advance(db, plan, bars, MONDAY)
    order = db.scalars(select(OrderIntent)).one()
    # Floor(11 * 50%) is five, one share already sold since the close.
    assert (order.qty, order.reason, order.status) == (4, "close_stop", "accepted")
    assert signed_in.put(path, json={"enabled": False}).status_code == 409
    watcher.advance(db, plan, bars, MONDAY)
    assert len(fake.placed) == 1
    fill(fake, order.broker_order_no, 4, 9000)
    executor.settle(db, account, sending=False)
    assert plan.state == "holding"
    for offset, price, count in [(1, 9000, 1), (2, 9500, 1), (3, 9000, 2)]:
        moment = MONDAY + timedelta(days=offset)
        db.clock["now"] = moment
        snapshot(db, account, moment, 6)
        close(db, account, (moment - timedelta(days=1)).replace(hour=18), 6, price)
        watcher.advance(db, plan, Bars(flat_day(moment.date(), price=9000)), moment)
        assert len(fake.placed) == count
    assert db.scalars(select(OrderIntent).order_by(OrderIntent.intent_id.desc())).first().qty == 3


def test_existing_holding_rules_can_be_enabled_and_disabled_independently(desk, signed_in):
    db, account = desk
    snapshot(db, account, MONDAY + timedelta(seconds=2), 10)
    path = f"/api/trading/close-stops/{account.account_id}/005930"
    guard = path.replace("close-stops", "guards")
    for invalid in (0, 101, 1.5):
        assert signed_in.put(path, json={"enabled": True, "loss_pct": 8, "sell_pct": invalid}).status_code == 422
    assert signed_in.put(path.replace(str(account.account_id), "99999", 1), json={"enabled": False}).status_code == 404
    settings = {"enabled": True, "loss_pct": 8, "sell_pct": 20}
    assert signed_in.put(path, json=settings).status_code == 200
    assert signed_in.put(guard, json={"steps": [{"trigger_pct": 2, "floor_pct": 1}]}).status_code == 200
    assert len(db.scalars(select(TradePlan)).all()) == 1
    assert signed_in.delete(guard).status_code == 204
    assert signed_in.get(path).json()["enabled"]
    assert signed_in.put(path, json={"enabled": False}).json()["enabled"] is False
    assert not db.scalars(select(OrderIntent)).all()


def test_partial_cancel_reprices_only_confirmed_remainder(desk, signed_in, fake, monkeypatch):
    db, account = desk
    friday = MONDAY - timedelta(days=3)
    monkeypatch.setattr("app.routers.trading.now", lambda: friday)
    path = f"/api/trading/close-stops/{account.account_id}/005930"
    snapshot(db, account, MONDAY + timedelta(seconds=1), 10)
    assert signed_in.put(path, json={"enabled": True, "loss_pct": 8, "sell_pct": 50}).status_code == 200
    close(db, account, friday.replace(hour=18), 10, 9000)
    plan = db.scalar(select(TradePlan))
    bars = Bars(flat_day(MONDAY.date(), price=9000))
    watcher.advance(db, plan, bars, MONDAY)
    intent = db.scalars(select(OrderIntent)).one()
    assert intent.qty == 5
    fill(fake, intent.broker_order_no, 2, 9000)
    executor.settle(db, account, sending=False)
    assert intent.applied_qty == 2
    db.clock["now"] = MONDAY + timedelta(minutes=2)
    watcher.advance(db, plan, bars, db.clock["now"])
    assert intent.cancel_requested_at
    assert len(fake.placed) == 1
    executor.settle(db, account, sending=False)
    assert intent.status == "done" and plan.close_stop["retry_left"] == 3
    snapshot(db, account, db.clock["now"] + timedelta(milliseconds=100), 8)
    watcher.advance(db, plan, bars, db.clock["now"])
    attempts = db.scalars(select(OrderIntent).order_by(OrderIntent.intent_id)).all()
    assert len(attempts) == 2 and attempts[1].qty == 3


def test_no_retroactive_intraday_or_zero_share_order(desk, signed_in, fake, monkeypatch):
    db, account = desk
    monkeypatch.setattr("app.routers.trading.now", lambda: MONDAY)
    path = f"/api/trading/close-stops/{account.account_id}/005930"
    snapshot(db, account, MONDAY + timedelta(seconds=1), 10)
    assert signed_in.put(path, json={"enabled": True, "loss_pct": 8, "sell_pct": 1}).status_code == 200
    plan = db.scalar(select(TradePlan))
    close(db, account, (MONDAY - timedelta(days=3)).replace(hour=18), 10, 8500)
    watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=8500)), MONDAY)
    assert "signal_date" not in plan.close_stop
    tomorrow = MONDAY + timedelta(days=1)
    close(db, account, MONDAY.replace(hour=15, minute=20), 10, 9000)
    watcher.advance(db, plan, Bars(flat_day(tomorrow.date(), price=8500)), tomorrow)
    assert "signal_date" not in plan.close_stop
    close(db, account, MONDAY.replace(hour=18), 10, 9000)
    snapshot(db, account, tomorrow, 10)
    watcher.advance(db, plan, Bars(flat_day(tomorrow.date(), price=8500)), tomorrow)
    assert plan.close_stop["target_qty"] == 0 and not plan.close_stop["pending"]
    assert not fake.placed


def test_recovery_during_watcher_downtime_arms_the_latest_close(desk):
    from app.trading.close_stop import recovered_during_gap
    from decimal import Decimal
    db, account = desk
    start = MONDAY.date()
    plan = TradePlan(account_id=account.account_id, symbol="005930")
    close(db, account, MONDAY.replace(hour=18), 10, 9600)
    assert recovered_during_gap(db, plan, start, start + timedelta(days=2), Decimal("8"))
    close(db, account, MONDAY.replace(hour=15, minute=25), 10, 9600)
    assert not recovered_during_gap(db, plan, start, start + timedelta(days=2), Decimal("8"))


def test_sent_and_working_manual_sales_reduce_the_same_target(desk):
    from app.models import Fill, Order
    from app.trading.close_stop import available_quantity
    from tests.test_trading import plan_of
    db, account = desk
    snapshot(db, account, MONDAY + timedelta(seconds=1), 12)
    rule = {"snapshot_at": (MONDAY - timedelta(days=3)).isoformat(), "base_qty": 10, "target_qty": 5}
    plan = plan_of(db, account, close_stop=rule, state="holding", held_qty=12)
    manual = Order(account_id=account.account_id, source="personal", origin="broker", symbol="005930",
        side="sell", broker_order_date=MONDAY.date(), ordered_at=MONDAY, order_qty=3, filled_qty=2, status="partially_filled")
    db.add(manual)
    db.flush()
    for granularity in ("single", "order_total"):
        db.add(Fill(account_id=account.account_id, order_id=manual.order_id, fill_key=granularity, symbol="005930",
            side="sell", qty=2, price_krw=9000, amount_krw=18000, source="personal", executed_at=MONDAY, granularity=granularity))
    db.commit()
    # The balance rose after an additional buy. Count the two fills only once and reserve the outstanding share.
    assert available_quantity(db, plan, MONDAY) == 2
    assert available_quantity(db, plan, MONDAY + timedelta(minutes=10)) is None


def test_strategy_plan_with_close_stop_keeps_time_exit_and_survives_disable(desk, signed_in, fake):
    from app.backtest import service
    from app.models import Strategy
    from app.routers.trading import schedule
    from tests.test_watcher import at

    db, account = desk
    service.ensure_strategies(db)
    version = db.scalar(select(Strategy).where(Strategy.key == "example_high")).versions[0]
    plan = TradePlan(
        account_id=account.account_id,
        version_id=version.version_id,
        trade_date=MONDAY.date(),
        symbol="005930",
        name="삼성전자",
        state="holding",
        budget_krw=100_000,
        stop_pct=4,
        trail_pct=9,
        exit_time="15:20",
        hold_days=0,
        held_qty=10,
        avg_entry_krw=10_000,
        highest_krw=10_000,
        bought_krw=100_000,
        close_stop={"enabled_at": MONDAY.isoformat(), "loss_pct": "8", "sell_pct": 50, "pending": False},
    )
    db.add(plan)
    db.commit()

    # Strategy plan with close_stop must still report and execute its scheduled closing time exit.
    sched = schedule(db, plan, None)
    assert sched["exit_day"] == MONDAY.date() and sched["exit_time"] == "15:20"

    # Disabling close_stop on a strategy plan clears close_stop without closing the strategy plan.
    path = f"/api/trading/close-stops/{account.account_id}/005930"
    res = signed_in.put(path, json={"enabled": False})
    assert res.status_code == 200 and res.json()["enabled"] is False
    db.refresh(plan)
    assert plan.state == "holding" and plan.close_stop is None

    # Re-attach close_stop and verify watcher still fires the strategy's 15:20 time exit.
    plan.close_stop = {"enabled_at": MONDAY.isoformat(), "loss_pct": "8", "sell_pct": 50, "pending": False}
    db.commit()
    watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=10_000)), at("15:20"))
    intent = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == "exit"))
    assert intent is not None and intent.reason == "time" and plan.state == "exiting"
