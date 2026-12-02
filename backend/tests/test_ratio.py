"""Limits as a share of the account: off by default, and then plans and orders are sized exactly as before."""
from decimal import Decimal

from sqlalchemy import select, text

from app import sync
from app.backtest import service
from app.models import AccountRatioLimit, AccountTradingSetting, AssignmentRatioLimit, MarketDay, OrderIntent, StrategyAssignment, StrategyVersion, TradePlan
from app.strategy import common as sb
from app.trading import planner, sizing, watcher
from tests.test_backtest import breakout_day, history
from tests.test_planner import assign
from tests.test_trading import MONDAY, desk  # noqa: F401  desk is a fixture
from tests.test_watcher import Bars, at


def worth(db, account, amount):
    snapshot = sync.latest_snapshot(db, account.account_id)
    snapshot.equity_krw = amount
    db.commit()


def entry_qty(db, account, signed_in, fake) -> tuple[Decimal, int]:
    """The budget of the plan the planner makes for 005930 and the shares the watcher orders on its signal."""
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    db.commit()
    assert planner.plan_day(db, at("09:00"), lambda symbol: history(end=MONDAY.date()))["made"] == 2
    plan = db.scalar(select(TradePlan).where(TradePlan.symbol == "005930"))
    watcher.advance(db, plan, Bars(breakout_day(MONDAY.date())), at("09:22"))
    return plan.budget_krw, db.scalar(select(OrderIntent.qty).where(OrderIntent.plan_id == plan.plan_id))


def test_without_a_share_the_plan_and_its_order_are_what_they_were(desk, fake, signed_in, monkeypatch):
    db, account = desk
    made, body = assign(signed_in, account.account_id)
    assert made.status_code == 201 and (made.json()["budget_pct"], made.json()["budget_applied_krw"]) == (None, 500_000)
    worth(db, account, 987_654_321)  # what the account is worth changes nothing while no share is set
    setting, assignment = db.get(AccountTradingSetting, account.account_id), db.scalar(select(StrategyAssignment))
    assert sizing.max_order(db, setting) == setting.max_order_krw == 300_000 and sizing.budget(db, assignment) == assignment.budget_krw == 500_000
    assert db.scalar(select(AccountRatioLimit)) is None and db.scalar(select(AssignmentRatioLimit)) is None
    listed = signed_in.get("/api/trading").json()["accounts"][0]
    assert (listed["max_order_pct"], listed["max_order_applied_krw"], listed["max_order_krw"]) == (None, 300_000, 300_000)
    # The quantity is the one the sizing formula gives for the fixed amounts: 300,000 a order at the price of the signal.
    budget, qty = entry_qty(db, account, signed_in, fake)
    price = int(db.scalar(select(OrderIntent.expected_price_krw)))
    params = service.STRATEGIES["example_high"].Params(**db.get(StrategyVersion, int(body["version_id"])).params)
    assert budget == 500_000 and qty == sb.quantity(500_000.0, float(price), price * 0.96, 300_000.0, 500_000.0, params) and qty > 0


def test_an_assignment_says_what_is_at_work_and_what_a_new_entry_could_use(desk, fake, signed_in):
    db, account = desk
    made, _ = assign(signed_in, account.account_id)
    assignment = db.scalar(select(StrategyAssignment))
    snapshot = sync.latest_snapshot(db, account.account_id)
    snapshot.buying_power_krw = 10_000_000
    db.commit()
    read = lambda: signed_in.get("/api/assignments").json()["assignments"][0]  # noqa: E731
    assert (read()["used_krw"], read()["available_krw"]) == (0, 500_000)
    # 20 shares held at 10,000 are 200,000 at work. A waiting plan holds nothing.
    for symbol, state, held in (("005930", "holding", 20), ("000660", "waiting", 0)):
        db.add(TradePlan(account_id=account.account_id, assignment_id=assignment.assignment_id, trade_date=MONDAY.date(), symbol=symbol, state=state, held_qty=held, avg_entry_krw=10_000 if held else None,
                         budget_krw=500_000, stop_pct=4, trail_pct=3))
    db.commit()
    assert (read()["used_krw"], read()["available_krw"]) == (200_000, 300_000)
    # Never more than the account can buy, and nothing once the budget is used up, whatever the account could buy.
    snapshot.buying_power_krw = 120_000
    db.commit()
    assert read()["available_krw"] == 120_000
    snapshot.buying_power_krw = 10_000_000
    db.scalar(select(TradePlan).where(TradePlan.symbol == "005930")).held_qty = 60
    db.commit()
    assert (read()["used_krw"], read()["available_krw"]) == (600_000, 0)


def test_a_database_without_the_tables_sizes_by_the_fixed_amounts(desk, fake, signed_in, monkeypatch):
    db, account = desk
    assign(signed_in, account.account_id)
    setting, assignment = db.get(AccountTradingSetting, account.account_id), db.scalar(select(StrategyAssignment))
    monkeypatch.setattr(db, "scalar", lambda statement, *a, **k: db.execute(text("SELECT * FROM a_table_that_is_not_there")) if "ratio_limits" in str(statement) else type(db).scalar(db, statement, *a, **k))
    assert sizing.max_order(db, setting) == 300_000 and sizing.budget(db, assignment) == 500_000
    monkeypatch.undo()
    assert db.scalar(select(TradePlan.plan_id).limit(1)) is None  # the session still works after the failed statement


def test_a_share_of_the_account_sets_the_largest_order_and_the_budget(desk, fake, signed_in):
    db, account = desk
    made, body = assign(signed_in, account.account_id)
    worth(db, account, 10_000_000)
    path, limits = f"/api/accounts/{account.account_id}/trading", {"auto_enabled": True, "max_order_krw": 300000, "daily_loss_limit_krw": 50000}
    # Out of range: refused, and what was stored stays.
    for wrong in (0, 100.5, -3):
        assert signed_in.put(path, json={**limits, "max_order_pct": wrong}).status_code == 422
        assert signed_in.put(f"/api/assignments/{made.json()['assignment_id']}", json={**body, "budget_pct": wrong}).status_code == 422
    assert db.scalar(select(AccountRatioLimit)) is None and db.scalar(select(AssignmentRatioLimit)) is None
    # 2% of 10,000,000 a order, and 30% of it as the budget.
    saved = signed_in.put(path, json={**limits, "max_order_pct": 2}).json()
    assert (float(saved["max_order_pct"]), saved["max_order_applied_krw"], saved["max_order_krw"], saved["equity_krw"]) == (2.0, 200_000, 300_000, 10_000_000)
    changed = signed_in.put(f"/api/assignments/{made.json()['assignment_id']}", json={**body, "budget_pct": 30}).json()
    assert (float(changed["budget_pct"]), changed["budget_applied_krw"], changed["budget_krw"]) == (30.0, 3_000_000, 500_000)
    assert "trading.max_order_pct" in [e["action"] for e in signed_in.get("/api/audit").json()["events"]]
    db.expire_all()
    budget, qty = entry_qty(db, account, signed_in, fake)
    price = int(db.scalar(select(OrderIntent.expected_price_krw)))
    assert budget == 3_000_000 and 0 < qty * price <= 200_000
    # Without a reading of the account the fixed amounts apply.
    worth(db, account, 0)
    assert sizing.max_order(db, db.get(AccountTradingSetting, account.account_id)) == 300_000 and sizing.budget(db, db.scalar(select(StrategyAssignment))) == 500_000
    worth(db, account, 10_000_000)
    # Leaving the share out removes it.
    assert signed_in.put(path, json=limits).json()["max_order_pct"] is None
    assert signed_in.put(f"/api/assignments/{made.json()['assignment_id']}", json=body).json()["budget_applied_krw"] == 500_000
    assert db.scalar(select(AccountRatioLimit)) is None and db.scalar(select(AssignmentRatioLimit)) is None
