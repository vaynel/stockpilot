"""The order executor against a fake KIS: what it refuses to send, that it sends once, and that plans follow fills."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import sync
from app.db import session_factory
from app.models import Account, AccountStop, AccountTradingSetting, Order, OrderIntent, Stock, Strategy, StrategyAssignment, StrategyVersion, TradePlan
from app.backtest import service
from app.trading import executor
from tests.test_accounts import KIS

KST = timezone(timedelta(hours=9))
MONDAY = datetime(2026, 11, 30, 10, 0, tzinfo=KST)


@pytest.fixture
def desk(signed_in, fake, monkeypatch):
    """A connected KIS account on a fixed Monday morning, switched on, with the halt lifted. Returns (db, account)."""
    clock = {"now": MONDAY}

    def tick():
        # Each reading is a moment later, as on a real clock: two balance snapshots never share an instant.
        clock["now"] += timedelta(milliseconds=50)
        return clock["now"]

    for module in (sync, executor):
        monkeypatch.setattr(module, "now", tick)
    fake.order_day = MONDAY.strftime("%Y%m%d")
    account_id = int(signed_in.post("/api/accounts", json=KIS).json()["account_id"])
    with session_factory()() as db:
        executor.control(db).halted = False
        db.add(AccountTradingSetting(account_id=account_id, auto_enabled=True, max_order_krw=300_000, daily_loss_limit_krw=50_000))
        db.commit()
        db.clock = clock
        yield db, db.get(Account, account_id)


def plan_of(db, account, symbol="005930", **values):
    plan = TradePlan(account_id=account.account_id, trade_date=MONDAY.date(), symbol=symbol, name="삼성전자", budget_krw=1_000_000, stop_pct=4, trail_pct=3, **values)
    db.add(plan)
    db.flush()
    return plan


def fill(fake, number, quantity, price):
    row = next(r for r in fake.placed if r["odno"] == number)
    row["tot_ccld_qty"], row["avg_prvs"], row["rmn_qty"] = str(quantity), str(price), str(int(row["ord_qty"]) - quantity)


def events(db, plan):
    db.refresh(plan)
    return [e.kind for e in plan.events]


def test_a_new_server_sends_nothing(signed_in, fake):
    account_id = int(signed_in.post("/api/accounts", json=KIS).json()["account_id"])
    with session_factory()() as db:
        account = db.get(Account, account_id)
        plan = TradePlan(account_id=account_id, trade_date=executor.today(), symbol="005930", budget_krw=1_000_000, stop_pct=4, trail_pct=3)
        db.add(plan)
        db.flush()
        intent = executor.new_intent(db, plan, "entry", 2, 84_500)
        db.commit()
        # The halt is on from the start, and the account has no switch at all.
        assert executor.send(db, intent.intent_id) == "held" and db.get(OrderIntent, intent.intent_id).hold_reason == "halted"
        executor.control(db).halted = False
        db.commit()
        assert executor.send(db, intent.intent_id) == "held" and db.get(OrderIntent, intent.intent_id).hold_reason == "account_off"
        assert fake.placed == [] and ("kis", "TTTC0012U") not in fake.calls
        assert [e.kind for e in db.get(TradePlan, plan.plan_id).events] == ["order_held", "order_held"]
        del account


def test_sell_switch_is_independent_of_buy_limits(signed_in):
    account_id = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    path = f"/api/accounts/{account_id}/trading"
    for sell in (False, True):
        response = signed_in.put(path + "/auto-sell", json={"auto_sell_enabled": sell})
        assert response.status_code == 200
        account = signed_in.get("/api/trading").json()["accounts"][0]
        assert (account["auto_enabled"], account["auto_sell_enabled"], account["max_order_krw"]) == (False, sell, None)


def test_sell_switch_blocks_pending_exit_until_reenabled(desk, signed_in, fake):
    db, account = desk
    path = f"/api/accounts/{account.account_id}/trading/auto-sell"
    plan = plan_of(db, account, state="holding", held_qty=2, avg_entry_krw=82_750)
    intent = executor.new_intent(db, plan, "exit", 2, 84_000, reason="trail")
    db.commit()
    assert signed_in.put(path, json={"auto_sell_enabled": False}).is_success
    assert executor.send(db, intent.intent_id) == "held" and intent.hold_reason == "auto_sell_off"
    assert fake.placed == []
    assert signed_in.put(path, json={"auto_sell_enabled": True}).is_success
    assert executor.send(db, intent.intent_id) == "accepted"
    assert len(fake.placed) == 1


def test_entry_is_sent_once_and_the_plan_follows_the_fills(desk, fake):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 3, 84_500)
    db.commit()
    assert executor.send(db, intent.intent_id) == "accepted"
    assert executor.send(db, intent.intent_id) == "accepted" and len(fake.placed) == 1   # a second call sends nothing
    db.refresh(plan)
    order = db.get(Order, db.get(OrderIntent, intent.intent_id).order_id)
    assert (plan.state, order.source, order.origin, order.broker_order_no) == ("entering", "auto", "stockpilot", "0000000001")
    # Two of three fill. The plan holds two, and what is left of the order is withdrawn.
    fill(fake, "0000000001", 2, 84_400)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.held_qty, plan.avg_entry_krw, plan.bought_krw) == ("holding", 2, Decimal(84_400), Decimal(168_800))
    assert fake.placed[0]["cncl_yn"] == "Y" and "cancel_requested" in events(db, plan)
    # The same fill read again changes nothing. The order row is the one the sync keeps, still marked automatic.
    executor.settle(db, account)
    db.refresh(plan)
    assert plan.held_qty == 2 and db.scalar(select(Order.source).where(Order.broker_order_no == "0000000001")) == "auto"
    assert db.query(Order).filter(Order.broker_order_no == "0000000001").count() == 1
    # The plan sells what it holds. A wish to sell more is cut to that.
    out = executor.new_intent(db, plan, "exit", 5, 85_000, reason="trail")
    db.commit()
    assert executor.send(db, out.intent_id) == "accepted" and fake.placed[1]["ord_qty"] == "2" and fake.placed[1]["sll_buy_dvsn_cd"] == "01"
    fill(fake, "0000000002", 2, 85_100)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.close_reason, plan.held_qty, plan.sold_krw - plan.bought_krw) == ("closed", "trail", 0, Decimal(1_400))


def test_lost_answer_is_not_sent_again_but_found_at_the_broker(desk, fake):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 1, 84_500)
    db.commit()
    fake.order_mode = "lost"
    assert executor.send(db, intent.intent_id) == "unknown"
    fake.order_mode = "accept"
    assert executor.send(db, intent.intent_id) == "unknown" and len(fake.placed) == 1
    # Nothing else of this plan goes out while one order is in doubt.
    assert executor.new_intent(db, plan, "entry", 1, 84_500) is None     # the seat is taken
    executor.reconcile(db, account)
    found = db.get(OrderIntent, intent.intent_id)
    assert (found.status, found.broker_order_no, found.broker_ref) == ("accepted", "0000000001", {"KRX_FWDG_ORD_ORGNO": "91252"})
    assert "order_found" in events(db, plan)


def test_a_buy_in_doubt_keeps_its_seat_and_is_never_sent_again(desk, fake):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 1, 84_500)
    db.commit()
    fake.order_mode = "timeout"
    assert executor.send(db, intent.intent_id) == "unknown"
    fake.order_mode = "accept"
    for minutes in (0, 2, 4):
        db.clock["now"] = MONDAY + timedelta(minutes=minutes)
        executor.settle(db, account)
    assert db.get(OrderIntent, intent.intent_id).status == "unknown" and fake.placed == []
    # The day after, an order that never showed is gone. Its plan ends without a buy.
    db.clock["now"] = MONDAY + timedelta(days=1)
    executor.settle(db, account)
    db.refresh(plan)
    assert (db.get(OrderIntent, intent.intent_id).status, plan.state, plan.close_reason, fake.placed) == ("cancelled", "closed", "expired", [])


def test_refusals_close_the_plan_and_three_in_a_row_stop_the_account(desk, fake):
    db, account = desk
    fake.order_mode = "reject"
    for symbol in ("005930", "000660", "035420"):
        plan = plan_of(db, account, symbol=symbol)
        intent = executor.new_intent(db, plan, "entry", 1, 84_500)
        db.commit()
        assert executor.send(db, intent.intent_id) == "rejected"
        db.refresh(plan)
        assert (plan.state, plan.close_reason) == ("closed", "refused")
    stop = db.scalar(select(AccountStop))
    assert stop.stop_type == "order_failures" and stop.resolved_at is None
    fake.order_mode = "accept"
    plan = plan_of(db, account, symbol="005380")
    intent = executor.new_intent(db, plan, "entry", 1, 84_500)
    db.commit()
    assert executor.send(db, intent.intent_id) == "held" and db.get(OrderIntent, intent.intent_id).hold_reason == "account_stopped"
    # The investor resolves the stop. The held order goes out at the next round.
    stop.resolved_at = MONDAY
    db.commit()
    executor.settle(db, account)
    assert db.get(OrderIntent, intent.intent_id).status == "accepted"


def test_limits_before_an_entry(desk, fake):
    db, account = desk
    service.ensure_strategies(db)
    version = db.scalar(select(StrategyVersion))
    assignment = StrategyAssignment(account_id=account.account_id, version_id=version.version_id, budget_krw=300_000, max_positions=2)
    db.add(assignment)
    db.flush()

    def held_reason(symbol, quantity, price, by_hand=False, **values):
        plan = plan_of(db, account, symbol=symbol, assignment_id=None if by_hand else assignment.assignment_id, **values)
        intent = executor.new_intent(db, plan, "entry", quantity, price)
        db.commit()
        status = executor.send(db, intent.intent_id) if intent else None
        db.refresh(plan)
        return status, db.get(OrderIntent, intent.intent_id).hold_reason if intent else None, plan.state

    assert held_reason("005930", 4, 84_500) == ("held", "over_max_order", "waiting")            # 338,000 for one order
    db.query(TradePlan).delete()
    db.commit()
    assert held_reason("000660", 2, 100_000) == ("accepted", None, "entering")                    # 200,000 of the 300,000 budget
    assert held_reason("035420", 2, 100_000) == ("held", "over_budget", "waiting")                # 400,000 would be working
    # The same stock twice. One assignment can not even store a second plan for it: this one was made by hand.
    assert held_reason("000660", 1, 50_000, by_hand=True) == (None, None, "closed")
    db.add(Stock(symbol="023440", name="거래정지 종목", market="KOSDAQ", trading_status="halted"))
    db.commit()
    assert held_reason("023440", 1, 500) == ("cancelled", "stock_restricted", "closed")
    assert held_reason("005380", 1, 2_000_000)[1] == "over_max_order"
    # The broker says 1,020,000 can be bought. An order beyond it waits even inside every other limit.
    db.get(AccountTradingSetting, account.account_id).max_order_krw = 5_000_000
    assignment.budget_krw, assignment.max_positions = 9_000_000, 9
    db.commit()
    assert held_reason("066570", 6, 200_000)[1] == "no_buying_power"
    assignment.max_positions = 1
    db.commit()
    assert held_reason("051910", 1, 100_000)[1] == "max_positions"
    assert [r["pdno"] for r in fake.placed] == ["000660"]


def test_daily_loss_stops_new_entries_but_not_exits(desk, fake):
    db, account = desk
    lost = plan_of(db, account, symbol="000660", state="closed", bought_krw=500_000, sold_krw=440_000)   # 60,000 lost today, limit 50,000
    holding = plan_of(db, account, symbol="005930", state="holding", held_qty=10, avg_entry_krw=84_000, bought_krw=840_000)
    entry = executor.new_intent(db, plan_of(db, account, symbol="035420"), "entry", 1, 100_000)
    out = executor.new_intent(db, holding, "exit", 10, 82_000, reason="stop")
    db.commit()
    assert executor.send(db, entry.intent_id) == "held" and db.get(OrderIntent, entry.intent_id).hold_reason == "account_stopped"
    assert db.scalar(select(AccountStop.stop_type)) == "daily_loss"
    # A stopped account still sells what its plans hold. The fake balance says 10 can be sold.
    assert executor.send(db, out.intent_id) == "accepted" and fake.placed[0]["ord_qty"] == "10"
    # The halt over everything holds exits too.
    executor.control(db).halted = True
    assert executor.new_intent(db, holding, "exit", 1, 82_000, reason="stop") is None      # its sell is already on the way
    other = plan_of(db, account, symbol="035420", state="holding", held_qty=1, avg_entry_krw=200_000, bought_krw=200_000)
    again = executor.new_intent(db, other, "exit", 1, 190_000, reason="stop")
    db.commit()
    assert executor.send(db, again.intent_id) == "held" and db.get(OrderIntent, again.intent_id).hold_reason == "halted"
    del lost


def test_monitor_uses_the_plans_saved_strategy_version(desk, signed_in):
    db, account = desk
    service.ensure_strategies(db)
    strategy = db.scalar(select(Strategy).where(Strategy.key == "example_high"))
    version = strategy.versions[0]
    assigned = plan_of(db, account, version_id=version.version_id, state="closed")
    manual = plan_of(db, account)
    db.commit()
    response = signed_in.get("/api/trading", params={"day": MONDAY.date().isoformat()})
    assert response.status_code == 200
    plans = {p["plan_id"]: (p["strategy_name"], p["version_no"]) for p in response.json()["plans"]}
    assert plans[str(assigned.plan_id)] == (strategy.name, version.version_no)
    assert plans[str(manual.plan_id)] == (None, None)
    assert signed_in.get("/api/docs").status_code == 200
    spec = signed_in.get("/api/openapi.json").json()
    assert "plans[].strategy_name" in spec["paths"]["/api/trading"]["get"]["description"]


def test_switches_over_the_api(signed_in, fake):
    kis = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    from tests.test_accounts import KIWOOM

    kiwoom = signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]
    state = signed_in.get("/api/trading").json()
    # Everything starts off: the halt is on and no account trades.
    assert state["halted"] is True and [(a["broker"], a["auto_enabled"], a["orders_supported"]) for a in state["accounts"]] == [("kis", False, True), ("kiwoom", False, False)]
    assert signed_in.put(f"/api/accounts/{kiwoom}/trading", json={"auto_enabled": True, "max_order_krw": 150000}).json()["code"] == "kiwoom_orders_disabled"
    assert signed_in.put(f"/api/accounts/{kis}/trading", json={"auto_enabled": True, "max_order_krw": 0}).status_code == 422
    on = signed_in.put(f"/api/accounts/{kis}/trading", json={"auto_enabled": True, "max_order_krw": 150000, "daily_loss_limit_krw": 20000}).json()
    assert (on["auto_enabled"], Decimal(on["max_order_krw"]), Decimal(on["daily_loss_limit_krw"])) == (True, 150000, 20000)
    assert signed_in.put("/api/trading/control", json={"halted": False, "reason": "첫 주문 시험"}).json()["halted"] is False
    with session_factory()() as db:
        db.add(AccountStop(account_id=int(kis), stop_type="order_failures", reason="3 orders refused in a row"))
        db.commit()
    stop = signed_in.get("/api/trading").json()["accounts"][0]["stop"]
    assert stop["stop_type"] == "order_failures"
    assert signed_in.post(f"/api/accounts/{kis}/trading/stops/{stop['stop_id']}/resolution").json()["stop"] is None
    with session_factory()() as db:
        from app.models import AuditEvent

        assert [a for (a,) in db.execute(select(AuditEvent.action).where(AuditEvent.action.like("trading.%")).order_by(AuditEvent.audit_id))] == ["trading.account_on", "trading.resume", "trading.stop_resolved"]


def test_a_swing_plan_sold_today_counts_in_the_loss_of_the_day(desk, fake):
    from datetime import timedelta
    from app.auth import now
    db, account = desk
    # Bought three days ago and sold out today at a loss of 60,000: over the limit of 50,000.
    swing = plan_of(db, account, symbol="000660", state="closed", bought_krw=500_000, sold_krw=440_000)
    swing.trade_date, swing.closed_at = executor.today() - timedelta(days=3), now()
    # A swing plan that closed on an earlier day does not count, and neither does one that is still held at its cost.
    old = plan_of(db, account, symbol="051910", state="closed", bought_krw=900_000, sold_krw=100_000)
    # Counted from the test's own Monday: two days before the real clock is that Monday itself from 2026-12-02 on.
    old.trade_date, old.closed_at = executor.today() - timedelta(days=5), MONDAY - timedelta(days=2)
    kept = plan_of(db, account, symbol="005930", state="holding", held_qty=10, avg_entry_krw=84_000, bought_krw=840_000)
    kept.trade_date = executor.today() - timedelta(days=1)
    db.commit()
    assert executor.day_pnl(db, account.account_id) == -60_000
    entry = executor.new_intent(db, plan_of(db, account, symbol="035420"), "entry", 1, 100_000)
    db.commit()
    assert executor.send(db, entry.intent_id) == "held" and db.scalar(select(AccountStop.stop_type)) == "daily_loss"
