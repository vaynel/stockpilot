"""The monitor and assignment list use the same decisions as the trading workers."""
from datetime import timedelta, timezone

import pytest
from sqlalchemy import select

from app import sync
from app.config import settings
from app.models import (Account, AccountStop, AccountTradingSetting, Fill, MarketDay, Order, OrderIntent,
                        RealizedMatch, Strategy, StrategyAssignment, StrategyVersion, User)
from app.trading import executor, planner, watcher
from tests.test_accounts import KIWOOM
from tests.test_backtest import flat_day
from tests.test_close_stop import snapshot
from tests.test_planner import assign
from tests.test_trading import MONDAY, desk, plan_of  # noqa: F401
from tests.test_watcher import Bars


def other_account(db, user_id):
    account = Account(user_id=user_id, broker="kis", environment="paper", broker_account_key="other",
                      account_number_masked="****", account_alias="예시", connection_status="disconnected")
    db.add(account)
    db.flush()
    return account


def monitor(client):
    response = client.get("/api/trading")
    assert response.status_code == 200
    return response.json()


def test_empty_lists_and_swagger(signed_in):
    data = monitor(signed_in)
    assert data["plans"] == [] and data["closed_today_count"] == 0
    assert signed_in.get("/api/assignments").json()["assignments"] == []
    assert signed_in.get("/api/docs").status_code == 200
    paths = signed_in.get("/api/openapi.json").json()["paths"]
    for path, fields in {
        "trading": ["closed_today_count", "realized_pnl_krw", "realized_known", "guard_sell_pct",
                    "guard_sell_qty", "guard_sell_reason", "close_stop_target_qty"],
        "assignments": ["ordering", "version_not_passed", "no_rules"],
    }.items():
        op = paths[f"/api/{path}"]["get"]
        assert all(field in op["description"] + op["responses"]["200"]["description"] for field in fields)


def test_closed_today_counts_all_own_accounts_at_kst_boundaries(desk, signed_in):
    db, account = desk
    start = MONDAY.replace(hour=0)
    end = start + timedelta(days=1)
    other = User(login_name="other", password_hash="unused")
    db.add(other)
    db.flush()
    for owner, at in [(account, start - timedelta(microseconds=1)), (account, start), (account, end),
                      (other_account(db, account.user_id), end - timedelta(microseconds=1)),
                      (other_account(db, other.user_id), start)]:
        plan_of(db, owner, state="closed", closed_at=at).trade_date -= timedelta(days=120)
    plan_of(db, account, state="closed", closed_at=MONDAY)
    db.commit()
    data = monitor(signed_in)
    assert data["closed_today_count"] == 3 and len(data["plans"]) == 1
    assert data["plans"][0]["realized_known"] is True and data["plans"][0]["realized_pnl_krw"] == 0
    assert signed_in.get("/api/trading?day=2026-11-27").json()["closed_today_count"] == 3


def sale(db, account, qty, *, plan=None, at=MONDAY):
    order = Order(account_id=account.account_id, symbol="005930", side="sell", source="auto" if plan else "personal",
                  origin="broker", status="filled", ordered_at=at, filled_at=at, order_qty=qty, filled_qty=qty)
    db.add(order)
    db.flush()
    if plan:
        intent = executor.new_intent(db, plan, "exit", qty, 110, reason="trail")
        intent.order_id, intent.applied_qty, intent.status = order.order_id, qty, "done"
        plan.sold_krw += 110 * qty
        db.flush()
    return order


def match(db, order, qty, *, daily=False):
    row = RealizedMatch(account_id=order.account_id, symbol=order.symbol,
                        exit_order_id=None if daily else order.order_id, exit_at=order.filled_at.replace(hour=15),
                        entry_source="unknown", exit_source=order.source, method="unknown",
                        qty=qty, entry_price_krw=100, exit_price_krw=110, gross_pnl_krw=10 * qty,
                        fee_krw=1, tax_krw=2, net_pnl_krw=10 * qty - 3)
    db.add(row)
    return row


def check_pnl(client, expected):
    plan, = monitor(client)["plans"]
    assert plan["realized_known"] is (expected is not None)
    assert plan["realized_pnl_krw"] == expected


def test_net_matches_survive_added_shares_and_rewritten_cost(desk, signed_in):
    db, account = desk
    plan = plan_of(db, account, state="holding", held_qty=7, bought_krw=900, avg_entry_krw=100,
                   profit_guard={"steps": []}, created_at=MONDAY - timedelta(hours=1))
    order = sale(db, account, 2, plan=plan)
    match(db, order, 1)
    db.commit()
    check_pnl(signed_in, None)
    match(db, order, 1)
    executor.event(db, plan, "own_shares_followed", held_before=7, held=10)
    executor.event(db, plan, "guard_updated")
    plan.avg_entry_krw, plan.bought_krw, plan.held_qty = 140, 1400, 10
    db.commit()
    check_pnl(signed_in, 14)
    executor.event(db, plan, "own_shares_followed", held_before=10, held=9)
    plan.held_qty = 9
    db.commit()
    check_pnl(signed_in, None)
    match(db, sale(db, account, 1), 1)
    db.commit()
    check_pnl(signed_in, 21)


def test_daily_net_only_for_sales_of_one_plan(desk, signed_in):
    db, account = desk
    plan = plan_of(db, account, state="holding", held_qty=2, bought_krw=500, avg_entry_krw=100)
    order = sale(db, account, 2, plan=plan)
    sale(db, account, 1, plan=plan)
    match(db, sale(db, other_account(db, account.user_id), 1), 1, daily=True)
    db.commit()
    check_pnl(signed_in, None)
    match(db, order, 3, daily=True)
    db.commit()
    check_pnl(signed_in, 27)
    match(db, sale(db, account, 1), 1, daily=True)
    db.commit()
    check_pnl(signed_in, None)


def test_personal_sale_must_belong_to_the_protected_holding(desk, signed_in):
    db, account = desk
    plan_of(db, account, state="closed", close_reason="manual", held_qty=0, bought_krw=200, avg_entry_krw=100,
            created_at=MONDAY - timedelta(minutes=10), closed_at=MONDAY, profit_guard={"steps": []})
    match(db, sale(db, account, 2, at=MONDAY - timedelta(hours=1)), 2)
    db.commit()
    check_pnl(signed_in, None)
    match(db, sale(db, account, 2), 2)
    db.commit()
    check_pnl(signed_in, 17)
    plan_of(db, account, state="holding", held_qty=3, bought_krw=300, avg_entry_krw=100,
            created_at=MONDAY - timedelta(minutes=1), profit_guard={"steps": []})
    db.commit()
    assert all(p["realized_pnl_krw"] is None and not p["realized_known"] for p in monitor(signed_in)["plans"])


def test_pending_fill_and_net_loss(desk, signed_in):
    db, account = desk
    plan = plan_of(db, account, state="exiting", held_qty=1, bought_krw=100, avg_entry_krw=100)
    order = sale(db, account, 1, plan=plan)
    loss = match(db, order, 1)
    loss.exit_price_krw, loss.gross_pnl_krw, loss.net_pnl_krw = 101, 1, -2
    intent = db.scalar(select(OrderIntent))
    intent.applied_qty, plan.sold_krw = 0, 0
    db.commit()
    check_pnl(signed_in, None)
    intent.applied_qty, plan.held_qty, plan.sold_krw = 1, 0, 101
    db.commit()
    check_pnl(signed_in, -2)


def test_mixed_personal_sale_leaves_strategy_net_unknown(desk, signed_in):
    db, account = desk
    _, body = assign(signed_in, account.account_id)
    plan = plan_of(db, account, state="holding", held_qty=3, bought_krw=400, avg_entry_krw=100,
                   version_id=int(body["version_id"]), created_at=MONDAY - timedelta(hours=1))
    buys = [Order(account_id=account.account_id, symbol=plan.symbol, side="buy", source=source,
                  origin="broker", status="filled", ordered_at=plan.created_at, filled_at=plan.created_at,
                  order_qty=4, filled_qty=4) for source in ("auto", "personal")]
    db.add_all(buys)
    db.flush()
    entry = executor.new_intent(db, plan, "entry", 4, 100)
    entry.order_id, entry.applied_qty, entry.status = buys[0].order_id, 4, "done"
    match(db, sale(db, account, 1, plan=plan), 1).entry_order_id = buys[0].order_id
    personal = sale(db, account, 2)
    match(db, personal, 1).entry_order_id = buys[0].order_id
    second = match(db, personal, 1)
    second.entry_order_id = buys[1].order_id
    db.commit()
    check_pnl(signed_in, None)
    second.entry_order_id = None
    db.commit()
    check_pnl(signed_in, None)
    second.entry_order_id = buys[0].order_id
    db.commit()
    check_pnl(signed_in, 21)


def test_guard_switch_floor_and_one_share(desk, signed_in, fake, monkeypatch):
    db, account = desk
    guard = {"steps": [{"trigger_pct": 5, "floor_pct": 1, "sell_pct": 25}]}
    plan = plan_of(db, account, state="holding", held_qty=9, avg_entry_krw=100, highest_krw=104, profit_guard=guard)
    db.commit()

    def schedule():
        return next(p["schedule"] for p in monitor(signed_in)["plans"] if p["plan_id"] == str(plan.plan_id))

    assert schedule()["guard_sell_pct"] is None and schedule()["guard_sell_qty"] == 0
    plan.highest_krw = 105
    account.auto_sell_enabled = False
    monkeypatch.setattr(settings(), "kiwoom_orders_enabled", True)
    other = db.get(Account, int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]))
    plan_of(db, other, state="holding", held_qty=4, avg_entry_krw=100, highest_krw=105, profit_guard=guard)
    db.commit()
    by_account = {p["account_id"]: p["schedule"] for p in monitor(signed_in)["plans"]}
    row = by_account[str(account.account_id)]
    assert row["guard_sell_pct"] == 25 and row["guard_sell_qty"] == 0 and "자동매도" in row["guard_sell_reason"]
    assert by_account[str(other.account_id)]["guard_sell_qty"] == 1
    account.auto_sell_enabled = True
    db.commit()
    assert schedule()["guard_sell_qty"] == 2
    plan.held_qty = 1
    db.commit()
    row = schedule()
    assert row["guard_sell_qty"] == 1 and row["guard_sell_reason"] is None
    assert row["close_stop_target_qty"] is None and not fake.placed
    watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=101)), MONDAY)
    assert db.scalar(select(OrderIntent.qty)) == row["guard_sell_qty"]


@pytest.mark.parametrize("block,reason", [
    ("halted", "전체"), ("account_disconnected", "연결"), ("no_credential", "연결"),
    ("kiwoom_orders_disabled", "증권사"), ("awaiting_reconcile", "확인"),
])
def test_guard_reports_executor_hold(desk, signed_in, fake, block, reason):
    db, account = desk
    if block == "kiwoom_orders_disabled":
        account = db.get(Account, int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]))
    plan = plan_of(db, account, state="holding", held_qty=9, avg_entry_krw=100, highest_krw=105,
                   profit_guard={"steps": [{"trigger_pct": 5, "floor_pct": 1, "sell_pct": 25}]})
    if block == "halted":
        executor.control(db).halted = True
    elif block == "account_disconnected":
        account.connection_status = "disconnected"
    elif block == "no_credential":
        account.credential = None
    elif block == "awaiting_reconcile":
        executor.new_intent(db, plan, "entry", 1, 100).status = "unknown"
    db.commit()
    row = monitor(signed_in)["plans"][0]["schedule"]
    assert row["guard_sell_qty"] == 0 and reason in row["guard_sell_reason"]
    watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=101)), MONDAY)
    intent = db.scalar(select(OrderIntent).where(OrderIntent.purpose == "exit"))
    assert intent.status == "held" and not fake.placed
    assert intent.hold_reason == ("account_disconnected" if block == "no_credential" else block)


@pytest.mark.parametrize("sellable", [10, 3, 0])
def test_guard_explains_fixed_stop_and_sellable_limit(desk, signed_in, sellable):
    db, account = desk
    plan = plan_of(db, account, state="holding", held_qty=9, avg_entry_krw=100, highest_krw=105,
                   profit_guard={"trail_activate_pct": 2, "trail_pct": 10, "trail_sell_pct": 20})
    pos = next(p for p in sync.latest_snapshot(db, account.account_id).positions if p.symbol == plan.symbol)
    pos.sellable_qty = sellable
    db.commit()
    row = monitor(signed_in)["plans"][0]["schedule"]
    assert row["guard_sell_pct"] == 20 and row["guard_sell_qty"] == min(9, sellable)
    assert ("고정 손절" if sellable else "매도 가능") in row["guard_sell_reason"]
    watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=94)), MONDAY)
    intent = db.scalar(select(OrderIntent))
    assert intent.reason == "stop"
    if sellable:
        assert intent.status == "accepted" and intent.qty == row["guard_sell_qty"]
    else:
        assert intent.status == "held" and intent.hold_reason == "nothing_sellable"


def pending_stop(db, account):
    day = MONDAY.date().isoformat()
    rule = dict(checked_on=day, order_day=day, snapshot_at=(MONDAY - timedelta(days=3)).isoformat(),
                base_qty=10, target_qty=5, pending=True, mark=100, sell_pct=50)
    return plan_of(db, account, state="holding", held_qty=10, avg_entry_krw=100, close_stop=rule)


def test_close_stop_reserved_sales_and_stale_balance(desk, signed_in, monkeypatch):
    db, account = desk
    moment = MONDAY + timedelta(minutes=5)
    monkeypatch.setattr("app.routers.trading.now", lambda: moment)
    plan = pending_stop(db, account)
    order = Order(account_id=account.account_id, symbol=plan.symbol, side="sell", source="personal",
                  origin="broker", status="partially_filled", ordered_at=MONDAY, order_qty=6, filled_qty=1,
                  broker_order_date=MONDAY.date())
    db.add(order)
    db.commit()

    def target():
        return monitor(signed_in)["plans"][0]["schedule"]["close_stop_target_qty"]

    assert target() is None
    snapshot(db, account, moment, 10)
    assert target() == 0
    watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=100)), moment)
    assert plan.close_stop["pending"] and not db.scalar(select(OrderIntent))
    order.order_qty = 5
    db.commit()
    assert target() == 1


def test_close_stop_kst_order_window(desk, signed_in, monkeypatch):
    db, account = desk
    plan = pending_stop(db, account)
    monkeypatch.setattr("app.routers.trading.now", lambda: moment.astimezone(timezone.utc))
    # The account was connected at 10:00. Move that snapshot to the opening boundary.
    snap = sync.latest_snapshot(db, account.account_id)
    for hour, minute, second, expected in [(8, 59, 59, 0), (9, 0, 0, 5), (15, 29, 59, 5), (15, 30, 0, 0)]:
        moment = MONDAY.replace(hour=hour, minute=minute, second=second)
        snap.as_of = moment
        db.commit()
        assert monitor(signed_in)["plans"][0]["schedule"]["close_stop_target_qty"] == expected
        if not expected:
            watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=100)), moment)
            assert plan.close_stop["pending"] and not db.scalar(select(OrderIntent))


def test_close_stop_matches_watcher_after_sale_and_repurchase(desk, signed_in, monkeypatch):
    db, account = desk
    moment = MONDAY + timedelta(minutes=5)
    monkeypatch.setattr("app.routers.trading.now", lambda: moment)
    db.clock["now"] = moment
    plan = pending_stop(db, account)
    rule = plan.close_stop
    db.commit()

    def target():
        return monitor(signed_in)["plans"][0]["schedule"]["close_stop_target_qty"]

    assert target() is None
    snapshot(db, account, moment, 10)
    for owner, qty in [(account, 2), (other_account(db, account.user_id), 5)]:
        db.add(Fill(account_id=owner.account_id, symbol=plan.symbol, side="sell", fill_key="sale",
                    qty=qty, executed_at=MONDAY, price_krw=110, amount_krw=110 * qty, source="personal", granularity="single"))
    db.commit()
    assert target() == 3
    account.auto_sell_enabled = False
    db.commit()
    assert target() == 0
    account.auto_sell_enabled = True
    plan.close_stop = {**rule, "target_qty": 2}
    db.commit()
    assert target() == 0
    plan.close_stop = {**rule, "retry_left": 1}
    db.commit()
    qty = target()
    assert qty == 1
    watcher.advance(db, plan, Bars(flat_day(MONDAY.date(), price=100)), moment)
    assert db.scalar(select(OrderIntent.qty)) == qty
    assert target() == 0


@pytest.mark.parametrize("state", ["on", "halted", "account_off", "version_not_passed", "account_stopped", "no_rules", "disabled"])
def test_ordering_agrees_with_planner(desk, signed_in, state):
    db, account = desk
    made, _ = assign(signed_in, account.account_id)
    assignment = db.get(StrategyAssignment, int(made.json()["assignment_id"]))
    version = db.get(StrategyVersion, assignment.version_id)
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    if state == "halted":
        executor.control(db).halted = True
    elif state == "account_off":
        db.delete(db.get(AccountTradingSetting, account.account_id))
    elif state == "version_not_passed":
        version.status = "failed"
    elif state == "account_stopped":
        db.add(AccountStop(account_id=account.account_id, stop_type="daily_loss", reason="예시"))
    elif state == "no_rules":
        db.get(Strategy, version.strategy_id).key = "missing_example"
    elif state == "disabled":
        assignment.enabled = False
    else:
        db.add(AccountStop(account_id=other_account(db, account.user_id).account_id, stop_type="daily_loss", reason="예시"))
    db.commit()
    ordering = signed_in.get("/api/assignments").json()["assignments"][0]["ordering"]
    assert ordering["state"] == ("account_off" if state == "disabled" else state)
    assert ordering["reason"].endswith(".")
    assert bool(list(planner.working(db, MONDAY, lambda _: [], "watch_group"))) == (state == "on")
