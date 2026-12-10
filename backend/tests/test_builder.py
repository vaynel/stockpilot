"""A strategy put together from factors: its rules, and the routes that make and remove one."""
from datetime import date, datetime, timedelta

import numpy as np
import pytest
from sqlalchemy import func, select

from app.backtest import service
from app.db import session_factory
from app.market.bars import SLOTS
from app.models import AuditEvent, BacktestRun, BacktestTrade, Strategy, StrategyAssignment, StrategyVersion, TradePlan
from app.strategy import composed
from tests.test_accounts import KIS
from tests.test_backtest import flat_day


def rising(days=60, end=date(2026, 11, 30), step=20):
    """Closes that climb a little every day: the trend is up and each day's high is a new high."""
    out = []
    for n in range(days, 0, -1):
        price = 10_000 + (days - n) * step
        d = flat_day(end - timedelta(days=n), price=price)
        d.high[10] = price + 50
        out.append(d)
    return out


def test_rules_are_read_and_wrong_ones_refused():
    assert composed.parse("cond.trend_up; high.near20>=0.95") == [("cond.trend_up", None, None), ("high.near20", ">=", 0.95)]
    for wrong in ("cond.trend_up>=1", "high.near20", "no.such", "high.near20>0.9", ""):
        with pytest.raises(ValueError):
            composed.Params(rules=wrong).check()
    with pytest.raises(ValueError):
        composed.Params(rules="cond.trend_up;cond.trend_up").check()
    composed.Params(rules="cond.trend_up;high.near20>=0.95").check()
    # A factor that needs the market's own bars can not be a rule: the strategy sees one stock.
    assert all(np.isfinite(f.compute(composed.daily(rising(days=200)))).any() for f in composed.usable().values())
    assert "cond.trend_up" in composed.usable() and len(composed.usable()) >= 10


def test_a_composed_rule_gives_the_line_of_the_days_before():
    before = rising()
    p = composed.Params(rules="cond.trend_up", high_days=20)
    line = composed.waiting_line(before, p)
    assert line is not None and line == max(d.high[10] for d in before[-20:])
    # A falling stock does not meet the rule, and a bound that is not reached does not either.
    falling = rising(step=-20)
    assert composed.waiting_line(falling, p) is None
    assert composed.waiting_line(before, composed.Params(rules="cond.trend_up;vola.atr14>=50")) is None
    # The entry is the first minute that closes above the line.
    day = flat_day(date(2026, 11, 30), price=before[-1].close[0])
    day.close[40] = line + 10
    assert composed.find_entry(day, before, p) == (40, line)
    assert composed.find_entry(day, before[:10], p) is None
    assert composed.history_days(p) >= 132 and SLOTS == len(day.close)


def test_a_strategy_is_built_listed_backtested_like_any_other_and_deleted(signed_in, fake):
    options = signed_in.get("/api/strategies/builder").json()
    keys = {f["key"]: f["kind"] for f in options["factors"]}
    assert keys["cond.trend_up"] == "condition" and keys["high.near120"] == "value" and options["max_rules"] == 5
    body = {"name": "신고가 근처 상승 추세", "rules": [{"factor": "cond.trend_up"}, {"factor": "high.near120", "op": ">=", "value": 0.95}], "high_days": 20, "hold_days": 5}
    made = signed_in.post("/api/strategies", json=body)
    assert made.status_code == 201, made.text
    built = made.json()
    assert built["key"] == f"composed:{built['strategy_id']}" and "상승 추세" in built["description"] and "20일 최고가" in built["description"]
    assert signed_in.post("/api/strategies", json=body).json()["code"] == "strategy_name_taken"
    wrong = signed_in.post("/api/strategies", json={**body, "name": "다른 이름", "rules": [{"factor": "cond.trend_up", "op": ">=", "value": 1}]})
    assert (wrong.status_code, wrong.json()["code"], wrong.json()["field"]) == (422, "invalid_rules", "rules")
    listed = {s["key"]: s for s in signed_in.get("/api/strategies").json()["strategies"]}
    mine = listed[built["key"]]
    assert mine["built"] is True and listed["example_range"]["built"] is False
    assert mine["versions"][0]["params"]["rules"] == "cond.trend_up;high.near120>=0.95" and mine["versions"][0]["params"]["hold_days"] == 5 and mine["versions"][0]["status"] == "untested"
    # The key leads to the rules of the composed module everywhere a strategy is looked up, and a new version keeps the rules.
    assert service.STRATEGIES[built["key"]] is composed
    again = signed_in.post(f"/api/strategies/{built['strategy_id']}/versions", json={"params": {**mine["versions"][0]["params"], "high_days": 60}, "note": "60일"})
    assert again.status_code == 201 and again.json()["params"]["rules"] == mine["versions"][0]["params"]["rules"]
    assert "example_high" in signed_in.get("/api/assignments").json()["wide_strategy_keys"] and built["key"] in signed_in.get("/api/assignments").json()["wide_strategy_keys"]
    # A strategy of the code can not be deleted, and neither can another investor's or one that does not exist.
    refused = signed_in.delete(f"/api/strategies/{listed['example_range']['strategy_id']}")
    assert (refused.status_code, refused.json()["code"]) == (409, "strategy_built_in")
    assert signed_in.delete("/api/strategies/99999999").json()["code"] == "strategy_not_found"
    with session_factory()() as db:
        owner = db.scalar(select(Strategy).where(Strategy.key == built["key"])).owner_user_id
        run = BacktestRun(user_id=owner, version_id=int(built["version_id"]), purpose="research", status="running", start_date=date(2026, 1, 1), end_date=date(2026, 2, 1),
                          universe={"kind": "symbols", "symbols": []}, account={}, criteria={})
        db.add(run)
        db.commit()
        # A run that is still going has to end first.
        assert signed_in.delete(f"/api/strategies/{built['strategy_id']}").json()["code"] == "backtest_running"
        run.status = "succeeded"
        run.trades.append(BacktestTrade(seq=1, trade_date=date(2026, 1, 5), symbol="005930", signal_at="09:10", entry_at="09:11", exit_at="15:20", entry_price_krw=10_000, exit_price_krw=10_100, qty=1,
                                        stop_pct=2, trail_pct=1.5, exit_reason="time", net_pnl_krw=80, return_pct=0.8))
        db.commit()
        run_id = run.run_id
    # The finished runs of the strategy and their trades go with it, and the audit log says how many.
    assert signed_in.delete(f"/api/strategies/{built['strategy_id']}").status_code == 204
    assert built["key"] not in {s["key"] for s in signed_in.get("/api/strategies").json()["strategies"]}
    assert signed_in.get(f"/api/backtests/{run_id}").json()["code"] == "backtest_not_found"
    with session_factory()() as db:
        assert db.scalar(select(func.count()).select_from(BacktestTrade).where(BacktestTrade.run_id == run_id)) == 0
        assert db.scalar(select(func.count()).select_from(StrategyVersion).where(StrategyVersion.strategy_id == int(built["strategy_id"]))) == 0
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == "strategy.delete", AuditEvent.target_id == built["strategy_id"]))
        assert event.changes == {"name": ["신고가 근처 상승 추세", None], "versions": [2, 0], "backtest_runs": [1, 0]}
    assert signed_in.delete(f"/api/strategies/{built['strategy_id']}").json()["code"] == "strategy_not_found"


def test_a_built_strategy_that_is_assigned_or_has_traded_is_not_deleted(signed_in, fake):
    built = signed_in.post("/api/strategies", json={"name": "지우지 못하는 전략", "rules": [{"factor": "cond.trend_up"}]}).json()
    account = int(signed_in.post("/api/accounts", json=KIS).json()["account_id"])
    path = f"/api/strategies/{built['strategy_id']}"
    with session_factory()() as db:
        # An assignment keeps the strategy even when it is switched off.
        assignment = StrategyAssignment(account_id=account, version_id=int(built["version_id"]), universe="bars_all", budget_krw=500_000, max_positions=2, enabled=False)
        db.add(assignment)
        db.commit()
        refused = signed_in.delete(path)
        assert (refused.status_code, refused.json()["code"], refused.json()["field"]) == (409, "strategy_assigned", "strategy_id")
        # A plan outlives its assignment and still points at the version it was made from.
        plan = TradePlan(account_id=account, assignment_id=assignment.assignment_id, version_id=int(built["version_id"]), trade_date=date(2026, 11, 30), symbol="005930", state="closed",
                         close_reason="expired", budget_krw=500_000, stop_pct=2, trail_pct=1.5)
        db.add(plan)
        db.commit()
        db.delete(assignment)
        db.commit()
        assert signed_in.delete(path).json()["code"] == "strategy_has_plans"
        db.delete(plan)
        db.commit()
    assert signed_in.delete(path).status_code == 204


def test_a_strategy_is_archived_with_its_evidence_and_taken_out(signed_in, fake):
    built = signed_in.post("/api/strategies", json={"name": "보관할 전략", "rules": [{"factor": "cond.trend_up"}]}).json()
    account = int(signed_in.post("/api/accounts", json=KIS).json()["account_id"])
    path = f"/api/strategies/{built['strategy_id']}/archive"
    body = {"category": "no_alpha", "reason": "거래 120건, 거래당 -0.3%. 같은 날 무작위 진입보다 -0.1%p."}
    with session_factory()() as db:
        version = db.get(StrategyVersion, int(built["version_id"]))
        version.status = "passed"
        assignment = StrategyAssignment(account_id=account, version_id=version.version_id, universe="bars_all", budget_krw=500_000, max_positions=2, enabled=True)
        db.add(assignment)
        db.commit()
        # A switched-on assignment still trades the strategy.
        refused = signed_in.put(path, json=body)
        assert (refused.status_code, refused.json()["code"], refused.json()["field"]) == (409, "strategy_in_use", "strategy_id")
        assignment.enabled = False
        db.commit()
        assignment_id = assignment.assignment_id
    archived = signed_in.put(path, json=body)
    assert archived.status_code == 200, archived.text
    first = archived.json()
    assert (first["category"], first["reason"]) == ("no_alpha", body["reason"])
    listed = {s["strategy_id"]: s for s in signed_in.get("/api/strategies").json()["strategies"]}
    assert listed[built["strategy_id"]]["archive"]["category"] == "no_alpha" and datetime.fromisoformat(listed[built["strategy_id"]]["archive"]["archived_at"]) == datetime.fromisoformat(first["archived_at"])
    # An archived strategy does not trade until it is taken out.
    change = {"account_id": str(account), "version_id": built["version_id"], "universe": "bars_all", "budget_krw": 500_000, "max_positions": 2, "enabled": True}
    refused = signed_in.put(f"/api/assignments/{assignment_id}", json=change)
    assert (refused.status_code, refused.json()["code"]) == (409, "strategy_archived")
    # Sending it again changes the words and keeps the time.
    again = signed_in.put(path, json={"category": "other", "reason": "다른 까닭"}).json()
    assert again["archived_at"] == first["archived_at"] and again["category"] == "other"
    assert signed_in.put(path, json={"category": "lost", "reason": "x"}).status_code == 422
    assert signed_in.put(path, json={"category": "other", "reason": ""}).status_code == 422
    assert signed_in.put("/api/strategies/99999999/archive", json=body).json()["code"] == "strategy_not_found"
    assert signed_in.delete(path).status_code == 204
    assert signed_in.delete(path).status_code == 204
    assert {s["strategy_id"]: s for s in signed_in.get("/api/strategies").json()["strategies"]}[built["strategy_id"]]["archive"] is None
    assert signed_in.put(f"/api/assignments/{assignment_id}", json=change).status_code == 200
    with session_factory()() as db:
        actions = db.scalars(select(AuditEvent.action).where(AuditEvent.target_type == "strategy", AuditEvent.target_id == built["strategy_id"]).order_by(AuditEvent.audit_id)).all()
        assert actions[1:] == ["strategy.archive", "strategy.archive", "strategy.unarchive"]
