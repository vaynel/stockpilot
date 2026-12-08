"""Assignments and the plans the planner makes from them each day."""
from datetime import timedelta

from sqlalchemy import select

from app.backtest import service
from app.db import session_factory
from app.models import AccountTradingSetting, MarketDay, Stock, Strategy, StrategyVersion, TradePlan
from app.trading import executor, planner, watcher
from tests.test_accounts import KIS
from tests.test_backtest import breakout_day, history
from tests.test_trading import KST, MONDAY, desk, fill  # noqa: F401  desk is a fixture
from tests.test_watcher import Bars, at


def assign(client, account_id, status="passed", symbols=("005930", "000660")):
    """A watch group, a version with the given status, and an assignment request. Returns (response, version id, group id)."""
    group = client.post("/api/watch-groups", json={"name": f"단타 후보 {status}"}).json()["group_id"]
    with session_factory()() as db:
        service.ensure_strategies(db)
        for symbol in symbols:
            db.merge(Stock(symbol=symbol, name=symbol, market="KOSPI"))
        version = db.scalar(select(Strategy).where(Strategy.key == "example_high")).versions[0]
        version.status = status
        db.commit()
        version_id = str(version.version_id)
    client.post(f"/api/watch-groups/{group}/items", json={"symbols": list(symbols)})
    body = {"account_id": str(account_id), "version_id": version_id, "watch_group_id": group, "budget_krw": 500000, "max_positions": 2}
    return client.post("/api/assignments", json=body), body


def test_only_a_passed_version_can_be_assigned(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    refused, body = assign(signed_in, account, status="failed")
    assert refused.status_code == 422 and refused.json()["code"] == "version_not_passed"
    made, body = assign(signed_in, account, status="passed")
    assert made.status_code == 201, made.text
    row = made.json()
    assert (row["strategy_name"], row["version_status"], row["symbol_count"], row["plans_today"], row["enabled"]) == ("예시 고가 돌파", "passed", 2, 0, True)
    assert signed_in.post("/api/assignments", json=body).json()["code"] == "assignment_exists"
    assert signed_in.post("/api/assignments", json={**body, "max_positions": 0}).status_code == 422
    path = f"/api/assignments/{row['assignment_id']}"
    assert signed_in.put(path, json={**body, "budget_krw": 300000, "enabled": False}).json()["enabled"] is False
    # A version that lost its pass can still be switched off, but not on again.
    with session_factory()() as db:
        db.get(StrategyVersion, int(body["version_id"])).status = "failed"
        db.commit()
    assert signed_in.put(path, json={**body, "enabled": False}).status_code == 200
    assert signed_in.put(path, json={**body, "enabled": True}).json()["code"] == "version_not_passed"
    assert signed_in.delete(path).status_code == 204 and signed_in.get("/api/assignments").json()["assignments"] == []


def test_planner_makes_one_plan_per_stock_a_day_and_the_watcher_trades_it(desk, fake, signed_in):
    db, account = desk
    made, _ = assign(signed_in, account.account_id)
    assert made.status_code == 201
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    db.add(Stock(symbol="023440", name="거래정지 종목", market="KOSDAQ", trading_status="halted"))
    db.commit()
    past = lambda symbol: history(end=MONDAY.date())  # noqa: E731
    assert planner.plan_day(db, at("09:00"), past) == {"made": 2, "assignments": 1}
    assert planner.plan_day(db, at("09:01"), past) == {"made": 0, "assignments": 1}       # nothing twice
    plans = db.scalars(select(TradePlan).order_by(TradePlan.symbol)).all()
    # The stop and the trail come from the ATR ratio of 4%: once and three quarters of it.
    assert [(p.symbol, p.state, float(p.stop_pct), float(p.trail_pct), p.budget_krw) for p in plans] == [("000660", "waiting", 4.0, 3.0, 500_000), ("005930", "waiting", 4.0, 3.0, 500_000)]
    # The watcher takes the plan from here: the signal of 09:21 becomes an order.
    plan = plans[1]
    watcher.advance(db, plan, Bars(breakout_day(MONDAY.date())), at("09:22"))
    assert plan.state == "entering" and fake.placed[0]["pdno"] == "005930"
    assert signed_in.get("/api/assignments").json()["assignments"][0]["plans_open"] == 2
    # An assignment whose plan is in the market can not be deleted.
    assert signed_in.delete(f"/api/assignments/{made.json()['assignment_id']}").json()["code"] == "assignment_busy"


def test_planner_makes_nothing_when_it_should_not(desk, fake, signed_in):
    db, account = desk
    assign(signed_in, account.account_id)
    past = lambda symbol: history(end=MONDAY.date())  # noqa: E731
    nothing = {"made": 0, "assignments": 0}
    db.add(MarketDay(day=MONDAY.date(), is_open=False))
    db.commit()
    assert planner.plan_day(db, at("09:00"), past) == nothing                              # the market is closed
    db.get(MarketDay, MONDAY.date()).is_open = True
    executor.control(db).halted = True
    db.commit()
    assert planner.plan_day(db, at("09:00"), past) == nothing                              # everything is halted
    executor.control(db).halted = False
    db.get(AccountTradingSetting, account.account_id).auto_enabled = False
    db.commit()
    assert planner.plan_day(db, at("09:00"), past) == nothing                              # the account is off
    db.get(AccountTradingSetting, account.account_id).auto_enabled = True
    db.commit()
    assert planner.plan_day(db, at("14:40"), past) == nothing                              # after the last entry time
    assert planner.plan_day(db, at("09:00"), lambda symbol: []) == {"made": 0, "assignments": 1}   # no history to size a stop
    # Yesterday's waiting plans are closed before today's are made.
    db.add(TradePlan(account_id=account.account_id, trade_date=MONDAY.date() - timedelta(days=3), symbol="005930", budget_krw=1, stop_pct=4, trail_pct=3))
    db.commit()
    assert planner.close_stale(db, at("09:00")) == 1 and db.scalar(select(TradePlan.close_reason)) == "expired"


def test_planner_follows_the_market_filter_of_a_strategy(desk, fake, signed_in):
    from app.backtest import service as backtests
    from app.models import StrategyAssignment, StrategyVersion
    from app.strategy import example_high
    db, account = desk
    assign(signed_in, account.account_id)
    # The assignment is moved to a version that enters only while the market is above its five-day average.
    trend = db.scalar(select(Strategy).where(Strategy.key == "example_high"))
    version = StrategyVersion(version_no=9, params=backtests.clean_params("example_high", {"market_ma_days": 5}), status="passed")
    trend.versions.append(version)
    db.flush()
    db.scalar(select(StrategyAssignment)).version_id = version.version_id
    db.commit()
    stock = history(end=MONDAY.date())
    def market(last):  # noqa: E306
        days = history(end=MONDAY.date())[-6:]
        for day, close in zip(days, [100, 100, 100, 100, 100, last]):
            day.close[:] = close
        return days
    past = lambda fall: lambda symbol: market(90 if fall else 110) if symbol == example_high.MARKET_SYMBOL else stock  # noqa: E731
    assert planner.plan_day(db, at("09:00"), past(True)) == {"made": 0, "assignments": 0}    # the market closed below its average yesterday
    assert planner.plan_day(db, at("09:00"), past(False)) == {"made": 2, "assignments": 1}


def test_planner_refreshes_missing_flows_on_demand_and_orders_by_rank_score(desk, fake, signed_in, monkeypatch):
    from dataclasses import dataclass
    from types import SimpleNamespace
    from app.market import investors
    from app.models import InvestorDaily, StrategyAssignment

    db, account = desk
    made, _ = assign(signed_in, account.account_id, symbols=("000660", "005930"))
    assert made.status_code == 201
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    db.commit()

    @dataclass
    class _P:
        atr_days: int = 14
        stop_atr_mult: float = 1.0
        stop_min: float = 2.0
        stop_max: float = 6.0
        trail_atr_mult: float = 0.75
        trail_min: float = 1.5
        trail_max: float = 6.0
        exit_time: str = "15:20"
        hold_days: int = 10
        entry_until: str = "14:30"

    fetched: list[str] = []
    stock_hist = history(end=MONDAY.date())
    last_day = stock_hist[-1].day

    def fake_ensure(session, symbol, today, days=14):
        fetched.append(symbol)
        # 005930 gets foreign > 0 & inst <= 0 (eligible); 000660 gets inst chase (not eligible).
        f_qty, i_qty = (500, -100) if symbol == "005930" else (100, 400)
        session.add(InvestorDaily(trade_date=last_day, symbol=symbol, close_krw=10_000, foreign_qty=f_qty, institution_qty=i_qty, foreign_mkrw=5, institution_mkrw=-1))
        session.commit()
        return True

    monkeypatch.setattr(investors, "ensure", fake_ensure)

    stub = SimpleNamespace(
        KEY="example_high",
        Params=_P,
        history_days=lambda p: 15,
        flow_days=lambda p: 1,
        eligible=lambda flows, p: bool(flows and flows[-1] and flows[-1][0] > 0 and flows[-1][1] <= 0),
        rank_score=lambda hist, p: 1.0,
    )
    monkeypatch.setitem(service.STRATEGIES, "example_high", stub)
    a = db.scalar(select(StrategyAssignment))
    v = db.get(StrategyVersion, a.version_id)
    v.params = {}
    db.commit()

    res = planner.plan_day(db, at("09:00"), lambda sym: stock_hist)
    assert res == {"made": 1, "assignments": 1}
    assert set(fetched) == {"000660", "005930"}
    plans = db.scalars(select(TradePlan)).all()
    assert [p.symbol for p in plans] == ["005930"]
