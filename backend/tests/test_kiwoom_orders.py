"""Orders to a fake Kiwoom: nothing leaves while the switch is off, and with it on the executor behaves as it does for KIS."""
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app import brokers, sync
from app.brokers import BrokerError, Kiwoom, pacing
from app.config import settings
from app.db import session_factory
from app.models import Account, AccountStop, AccountTradingSetting, Order, OrderIntent
from app.trading import executor
from tests.test_accounts import KIS, KIWOOM
from tests.test_trading import MONDAY, events, plan_of

ORDER_CALLS = {("kiwoom", "kt10000"), ("kiwoom", "kt10001"), ("kiwoom", "kt10003")}


@pytest.fixture
def switch(monkeypatch):
    """Turns the Kiwoom order switch on for one test. Only the fake broker is behind it."""
    monkeypatch.setattr(settings(), "kiwoom_orders_enabled", True)


@pytest.fixture
def desk(signed_in, fake, monkeypatch):
    """A connected Kiwoom account on a fixed Monday morning, switched on, with the halt lifted. Returns (db, account)."""
    clock = {"now": MONDAY}

    def tick():
        clock["now"] += timedelta(milliseconds=50)
        return clock["now"]

    for module in (sync, executor):
        monkeypatch.setattr(module, "now", tick)
    fake.order_day = MONDAY.strftime("%Y%m%d")
    account_id = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    with session_factory()() as db:
        executor.control(db).halted = False
        db.add(AccountTradingSetting(account_id=account_id, auto_enabled=True, max_order_krw=300_000, daily_loss_limit_krw=50_000))
        db.commit()
        db.clock = clock
        yield db, db.get(Account, account_id)


def fill(fake, number, quantity, price):
    row = next(r for r in fake.placed if r["ord_no"] == number)
    row["cntr_qty"], row["cntr_uv"], row["ord_remnq"] = str(quantity), str(price), str(int(row["ord_qty"]) - quantity)


def test_the_switch_is_off_unless_the_server_is_told(desk, fake):
    db, account = desk
    assert settings().kiwoom_orders_enabled is False and brokers.orders_blocked("kiwoom") == "kiwoom_orders_disabled" and brokers.orders_blocked("kis") is None
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 1, 84_500)
    db.commit()
    assert executor.send(db, intent.intent_id) == "held" and db.get(OrderIntent, intent.intent_id).hold_reason == "kiwoom_orders_disabled"
    # The broker client refuses by itself too, whoever calls it.
    api = brokers.client("kiwoom", "real")
    for call in (lambda: api.place_order("token-1", "005930", "buy", 1, 84_500), lambda: api.cancel_order("token-1", "0000001", {"stk_cd": "005930"})):
        with pytest.raises(BrokerError) as refused:
            call()
        assert refused.value.code == "kiwoom_orders_disabled"
    assert fake.placed == [] and not ORDER_CALLS & set(fake.calls)


def test_the_screen_sees_the_switch(signed_in, fake, monkeypatch):
    kiwoom = signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]
    kis = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    body = {"auto_enabled": True, "max_order_krw": 150000}
    assert [(a["broker"], a["orders_supported"]) for a in signed_in.get("/api/trading").json()["accounts"]] == [("kiwoom", False), ("kis", True)]
    refused = signed_in.put(f"/api/accounts/{kiwoom}/trading", json=body)
    assert (refused.status_code, refused.json()["code"]) == (422, "kiwoom_orders_disabled")
    assert signed_in.put(f"/api/accounts/{kis}/trading", json=body).json()["auto_enabled"] is True
    monkeypatch.setattr(settings(), "kiwoom_orders_enabled", True)
    assert signed_in.get("/api/trading").json()["accounts"][0]["orders_supported"] is True
    assert signed_in.put(f"/api/accounts/{kiwoom}/trading", json=body).json()["auto_enabled"] is True


def test_buy_is_taken_once_and_the_plan_follows_the_fills(desk, fake, switch):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 3, 84_500)
    db.commit()
    assert executor.send(db, intent.intent_id) == "accepted"
    assert executor.send(db, intent.intent_id) == "accepted" and len(fake.placed) == 1   # a second call sends nothing
    sent = db.get(OrderIntent, intent.intent_id)
    order = db.get(Order, sent.order_id)
    assert (sent.broker_order_no, sent.broker_ref, order.source, order.origin) == ("0000001", {"stk_cd": "005930"}, "auto", "stockpilot")
    assert (fake.placed[0]["io_tp_nm"], fake.placed[0]["ord_qty"], fake.placed[0]["ord_uv"], fake.placed[0]["dmst_stex_tp"]) == ("현금매수", "3", "84500", "KRX")
    # Two of three fill. The plan holds two, and what is left of the order is withdrawn.
    fill(fake, "0000001", 2, 84_400)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.held_qty, plan.avg_entry_krw, plan.bought_krw) == ("holding", 2, Decimal(84_400), Decimal(168_800))
    assert fake.placed[0]["mdfy_cncl"] == "취소" and ("kiwoom", "kt10003") in fake.calls and "cancel_requested" in events(db, plan)
    # The same fill read again changes nothing, and one order row stands for it.
    executor.settle(db, account)
    db.refresh(plan)
    assert plan.held_qty == 2 and db.query(Order).filter(Order.broker_order_no == "0000001").count() == 1
    # The plan sells what it holds. A wish to sell more is cut to that.
    out = executor.new_intent(db, plan, "exit", 5, 85_000, reason="trail")
    db.commit()
    assert executor.send(db, out.intent_id) == "accepted" and (fake.placed[1]["ord_qty"], fake.placed[1]["io_tp_nm"]) == ("2", "현금매도")
    fill(fake, "0000002", 2, 85_100)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.close_reason, plan.held_qty, plan.sold_krw - plan.bought_krw) == ("closed", "trail", 0, Decimal(1_400))


def test_refusals_close_the_plan_and_three_in_a_row_stop_the_account(desk, fake, switch):
    db, account = desk
    fake.order_mode = "reject"
    for symbol in ("005930", "000660", "005380"):
        plan = plan_of(db, account, symbol=symbol)
        intent = executor.new_intent(db, plan, "entry", 1, 84_500)
        db.commit()
        assert executor.send(db, intent.intent_id) == "rejected" and "매수증거금" in db.get(OrderIntent, intent.intent_id).hold_reason
        db.refresh(plan)
        assert (plan.state, plan.close_reason) == ("closed", "refused")
    assert fake.placed == [] and db.scalar(select(AccountStop)).stop_type == "order_failures"


def test_lost_answer_is_not_sent_again_but_found_at_the_broker(desk, fake, switch):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 1, 84_500)
    db.commit()
    fake.order_mode = "lost"
    assert executor.send(db, intent.intent_id) == "unknown"
    fake.order_mode = "accept"
    assert executor.send(db, intent.intent_id) == "unknown" and len(fake.placed) == 1
    assert executor.new_intent(db, plan, "entry", 1, 84_500) is None     # the seat is taken
    executor.reconcile(db, account)
    found = db.get(OrderIntent, intent.intent_id)
    assert (found.status, found.broker_order_no, found.broker_ref) == ("accepted", "0000001", {"stk_cd": "005930"})
    assert "order_found" in events(db, plan)
    # The order found this way can still be withdrawn.
    assert executor.cancel(db, found) is True and fake.placed[0]["mdfy_cncl"] == "취소"


def test_a_buy_in_doubt_keeps_its_seat_and_is_never_sent_again(desk, fake, switch):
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


def test_limits_hold_a_kiwoom_order_as_they_hold_any_other(desk, fake, switch):
    db, account = desk
    plan = plan_of(db, account)
    big = executor.new_intent(db, plan, "entry", 4, 84_500)       # 338,000 won, over the 300,000 of one order
    db.commit()
    assert executor.send(db, big.intent_id) == "held" and db.get(OrderIntent, big.intent_id).hold_reason == "over_max_order"
    executor.control(db).halted = True
    db.commit()
    small = executor.new_intent(db, plan_of(db, account, symbol="000660"), "entry", 1, 84_500)
    db.commit()
    assert executor.send(db, small.intent_id) == "held" and db.get(OrderIntent, small.intent_id).hold_reason == "halted"
    assert fake.placed == [] and brokers.client("kiwoom", "real").buying_power("token-1") == Decimal(2_350_000)


def test_market_data_calls_stay_under_three_a_second_and_accounts_keep_the_shorter_gap(monkeypatch):
    waits = []
    monkeypatch.setattr(pacing, "wait_turn", lambda scope, interval, recheck=None: waits.append(interval) or 0.0)
    api = Kiwoom("real", httpx.MockTransport(lambda request: httpx.Response(200, json={"return_code": 0})))
    monkeypatch.setattr(Kiwoom, "PAUSE", 0.25)
    monkeypatch.setattr(Kiwoom, "MARKET_PAUSE", 0.36)
    for path in ("/api/dostk/chart", "/api/dostk/mrkcond", "/api/dostk/stkinfo", "/api/dostk/thme", "/api/dostk/acnt"):
        api._call("token", "ka00000", {}, path)
    assert waits == [0.36, 0.36, 0.36, 0.36, 0.25] and 1 / waits[0] < 3
    api.PAUSE = 0.8  # a bulk job that asks for an even wider gap keeps it
    api._call("token", "ka00000", {}, "/api/dostk/chart")
    assert waits[-1] == 0.8
