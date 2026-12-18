"""Strategy and daytrade summaries over synthetic runs, closed plans and events."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import event, text

from app import import_myfin_rules
from app.db import engine, session_factory
from app.models import (
    Account, BacktestRun, DaytradeConfig, DaytradeEvent, MyfinRule, Strategy, StrategyVersion, User,
)
from app.routers import daytrade
from tests.test_trading import desk, plan_of  # noqa: F401

DAY = date(2025, 1, 2)


def account_for(db, user_id=None):
    if user_id is None:
        other = User(login_name="other", password_hash="x")
        db.add(other)
        db.flush()
        user_id = other.user_id
    account = Account(user_id=user_id, broker="kis", environment="paper", broker_account_key="test",
                      account_number_masked="test", account_alias="test", connection_status="disconnected")
    db.add(account)
    db.flush()
    return account


def test_version_results_and_strategy_totals(desk, signed_in):
    db, account = desk
    second = account_for(db, account.user_id)
    other = account_for(db)
    versions = [StrategyVersion(version_no=i, params={}) for i in range(1, 5)]
    db.add(Strategy(key="sample", name="sample", versions=versions))
    db.flush()
    first, research, empty, unused = versions

    def run(version, metrics, purpose="formal", status="succeeded", user_id=account.user_id):
        row = BacktestRun(user_id=user_id, version_id=version.version_id, purpose=purpose, status=status,
                          start_date=DAY, end_date=DAY, universe={"kind": "symbols", "symbols": []},
                          account={}, criteria={}, metrics=metrics, verdict="failed" if purpose == "formal" else None)
        db.add(row)
        db.flush()
        return row

    run(first, {"return_pct": 90})
    latest = run(first, {"trades": 3, "return_pct": -2, "profit_factor": 0.5, "max_drawdown_pct": 4})
    run(first, {"return_pct": 80}, purpose="research")
    for status in ("queued", "running", "failed"):
        run(first, None, status=status)
    run(first, {"return_pct": 70}, user_id=other.user_id)
    best = run(research, {"trades": 1, "return_pct": 1}, purpose="research")
    run(empty, {"trades": 0, "return_pct": None})

    for owner, version, bought, sold in [
        (account, first, 100, 115), (second, first, 200, 180), (other, first, 100, 999),
        (account, research, 100, 105), (account, unused, 0, 0), (account, None, 1, 10),
    ]:
        plan_of(db, owner, version_id=version.version_id if version else None,
                state="closed", bought_krw=bought, sold_krw=sold)
    plan_of(db, account, version_id=unused.version_id, state="holding", bought_krw=100)
    db.commit()

    rows = signed_in.get("/api/strategies").json()["strategies"]
    strategy = next(s for s in rows if s["key"] == "sample")
    a, b, c, d = strategy["versions"]
    formal = a["latest_formal"]
    created_at = next(r["created_at"] for r in signed_in.get("/api/backtests").json()["backtests"]
                      if r["run_id"] == str(latest.run_id))
    assert formal == {"run_id": str(latest.run_id), "created_at": created_at,
                      "start_date": DAY.isoformat(), "end_date": DAY.isoformat(), "verdict": "failed",
                      **latest.metrics}
    assert b["latest_formal"] is d["latest_formal"] is None
    assert c["latest_formal"]["trades"] == 0
    assert all(c["latest_formal"][key] is None for key in ("profit_factor", "return_pct", "max_drawdown_pct"))
    assert a["real"] == {"trades": 2, "bought_krw": 300, "net_pnl_krw": -5, "return_pct": -1.67}
    assert b["real"] == {"trades": 1, "bought_krw": 100, "net_pnl_krw": 5, "return_pct": 5}
    assert c["real"] is d["real"] is None
    assert strategy["real"] == {"trades": 3, "net_pnl_krw": 0, "return_pct": 0}
    assert strategy["backtest"]["run_id"] == str(best.run_id)
    assert strategy["backtest"]["purpose"] == "research"

    # A completed formal run still wins over newer research when its metrics are missing.
    no_metrics = run(research, None)
    run(research, {"trades": 1, "return_pct": 99}, purpose="research")
    db.commit()
    rows = signed_in.get("/api/strategies").json()["strategies"]
    strategy = next(s for s in rows if s["key"] == "sample")
    formal = strategy["versions"][1]["latest_formal"]
    assert formal["run_id"] == str(no_metrics.run_id)
    assert formal["trades"] is None and formal["return_pct"] is None and formal["profit_factor"] is None
    assert strategy["backtest"]["run_id"] == str(latest.run_id)


def test_strategy_query_count_is_independent_of_list_size(signed_in):
    def reads():
        queries = []

        def count(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("SELECT"):
                queries.append(1)

        event.listen(engine(), "before_cursor_execute", count)
        try:
            rows = signed_in.get("/api/strategies").json()["strategies"]
            return len(rows), len(queries)
        finally:
            event.remove(engine(), "before_cursor_execute", count)

    signed_in.get("/api/strategies")  # Register the built-in examples.
    before, count = reads()
    with session_factory()() as db:
        for i in range(12):
            db.add(Strategy(key=f"test-{i}", name="test", versions=[
                StrategyVersion(version_no=n, params={}) for n in (1, 2)
            ]))
        db.commit()
    assert count > 0 and reads() == (before + 12, count)


@pytest.fixture
def myfin_source(signed_in):
    # The temporary MyFin tables disappear when the source transaction rolls back.
    with engine().connect() as source:
        source.execute(text("""
            create temporary table auto_trading_realized_trade_metrics (
                scenario_id text, account_id int, net_pnl numeric, return_pct numeric,
                entry_price numeric, quantity numeric
            );
            insert into auto_trading_realized_trade_metrics values
                ('known', 1, 2, 1, 100, 2), ('known', 2, -1, -4, 50, 0.5),
                ('partial', 1, 1, 1, 100, 1), ('partial', 1, 1, null, null, 1),
                ('zero', 1, 0, 0, 1, 0), ('negative', 1, 0, 0, -1, 1);
            create temporary table scenario_rule_slots (
                scenario_id text, rule_type text, slot_role text, param_formula text, sort_order int
            );
            create temporary table scenarios (
                scenario_id text, name text, timeframe text, lifecycle text, description text, market_fit text,
                required jsonb, bonus jsonb, penalty jsonb, factor_conditions jsonb, exclusions jsonb,
                invalidation jsonb, builder_spec jsonb
            );
            create temporary table auto_trading_scenario_validation_marks (
                scenario_id text, validation_status text, sample_size int, profit_factor numeric, mdd_pct numeric,
                benchmark text, metrics jsonb, window_start date, window_end date, dsr numeric
            );
            insert into auto_trading_scenario_validation_marks (scenario_id, validation_status, metrics)
            select key, 'PENDING', jsonb_build_object('real_bought_krw', 999)
            from unnest(array['known', 'empty', 'partial', 'zero', 'negative']) as key;
        """))
        yield source


def test_myfin_purchase_total_uses_the_same_trades_as_pnl(myfin_source):
    rows = {row[0]: tuple(row[1:]) for row in myfin_source.execute(text(import_myfin_rules.REAL))}
    assert rows["known"] == (2, 1, Decimal("-1.5"), 225)
    assert rows["partial"][-1] is None
    assert rows["zero"][-1] is None
    assert rows["negative"][-1] is None


def test_myfin_import_replaces_legacy_rules_and_exposes_only_real_totals(signed_in, myfin_source):
    assert signed_in.get("/api/myfin-rules").json()["rules"] == []
    with session_factory()() as db:
        # A validation metric from an earlier copy is not a total of real trades.
        db.add(MyfinRule(rule_key="known", name="known", definition={}, validation_status="PENDING",
                         metrics={"real_bought_krw": 999}, real_trades=2, real_net_pnl_krw=1))
        db.commit()
        assert signed_in.get("/api/myfin-rules").json()["rules"][0]["real_bought_krw"] is None
        import_myfin_rules.import_rules(myfin_source, db)
        db.commit()
    rules = {r["rule_key"]: r for r in signed_in.get("/api/myfin-rules").json()["rules"]}
    assert {k: r["real_bought_krw"] for k, r in rules.items()} == {
        "known": 225, "empty": None, "partial": None, "zero": None, "negative": None,
    }
    assert rules["known"]["real_trades"] == 2
    assert rules["known"]["real_net_pnl_krw"] == 1
    assert rules["known"]["real_avg_return_pct"] == -1.5
    assert rules["partial"]["real_trades"] == 2 and rules["partial"]["real_net_pnl_krw"] == 2
    myfin_source.execute(text("delete from auto_trading_scenario_validation_marks"))
    with session_factory()() as db:
        with pytest.raises(ValueError, match="No MyFin rules"):
            import_myfin_rules.import_rules(myfin_source, db)
        assert db.get(MyfinRule, "known") is not None


def test_shadow_day_includes_exits_before_the_last_200_and_ignores_mode(desk, signed_in):
    db, account = desk
    path = "/api/daytrade"
    initial = signed_in.get(path, params={"trade_date": DAY}).json()
    assert initial["events"] == []
    assert initial["summary"]["shadow_day_exits"] == 0
    assert initial["summary"]["shadow_day_pnl_krw"] == "0"
    config_id = int(initial["config"]["config_id"])
    other = account_for(db)
    theirs = DaytradeConfig(user_id=other.user_id, account_id=other.account_id)
    db.add(theirs)
    db.flush()

    def record(pnl, kind="exit", mode="shadow", day=DAY, config=config_id):
        db.add(DaytradeEvent(config_id=config, trade_date=day, symbol="test", mode=mode, event_type=kind, pnl_krw=pnl))

    record(500, config=theirs.config_id)
    record(500, day=DAY - timedelta(days=1))
    record(Decimal("-10.4"))
    for _ in range(198):
        record(1, kind="skip")
    record(0)
    record(Decimal("2.6"))
    record(9, mode="live")
    db.commit()

    for mode, size, exits, pnl in [("", 200, 3, "12"), ("shadow", 200, 2, "3"), ("live", 1, 1, "9")]:
        result = signed_in.get(path, params={"trade_date": DAY, **({"mode": mode} if mode else {})}).json()
        summary = result["summary"]
        assert (len(result["events"]), summary["exits"], summary["net_pnl_krw"]) == (size, exits, pnl)
        assert (summary["shadow_day_exits"], summary["shadow_day_pnl_krw"]) == (3, "-8")


def test_shadow_day_and_list_share_a_snapshot(signed_in):
    path = f"/api/daytrade?trade_date={DAY}"
    config_id = int(signed_in.get(path).json()["config"]["config_id"])
    inserted = False

    def insert_after_read(conn, cursor, statement, parameters, context, executemany):
        nonlocal inserted
        if not inserted and statement.startswith("SELECT") and "daytrade_events" in statement:
            inserted = True
            with session_factory()() as writer:
                writer.add(DaytradeEvent(config_id=config_id, trade_date=DAY, symbol="test",
                                         mode="shadow", event_type="exit", pnl_krw=3))
                writer.commit()

    event.listen(engine(), "after_cursor_execute", insert_after_read)
    try:
        before = signed_in.get(path).json()
    finally:
        event.remove(engine(), "after_cursor_execute", insert_after_read)
    assert inserted
    assert before["events"] == [] and before["summary"]["shadow_day_exits"] == 0
    assert before["summary"]["shadow_day_pnl_krw"] == "0"
    after = signed_in.get(path).json()
    assert len(after["events"]) == after["summary"]["shadow_day_exits"] == 1
    assert after["summary"]["shadow_day_pnl_krw"] == "3"
    live = signed_in.get(path + "&mode=live").json()
    assert live["events"] == [] and live["summary"]["shadow_day_pnl_krw"] == "3"


def test_default_trade_date_at_korean_midnight(signed_in, monkeypatch):
    path = "/api/daytrade"
    config_id = int(signed_in.get(path).json()["config"]["config_id"])
    midnight = datetime(2025, 1, 2, 15, tzinfo=timezone.utc)
    tomorrow = DAY + timedelta(days=1)
    with session_factory()() as db:
        for day, pnl in [(DAY, 1), (tomorrow, 2)]:
            db.add(DaytradeEvent(config_id=config_id, trade_date=day, symbol="test",
                                 mode="shadow", event_type="exit", pnl_krw=pnl))
        db.commit()
    # The first request starts just before midnight and finishes after midnight.
    clock = iter([midnight - timedelta(microseconds=1)])
    monkeypatch.setattr(daytrade, "now", lambda: next(clock, midnight))
    for day, pnl in [(DAY, "1"), (tomorrow, "2")]:
        body = signed_in.get(path).json()
        assert body["today"] == body["summary"]["trade_date"] == day.isoformat()
        assert [e["trade_date"] for e in body["events"]] == [day.isoformat()]
        assert body["summary"]["shadow_day_pnl_krw"] == pnl


def test_shadow_day_missing_exit_pnl_is_unknown(signed_in):
    path = f"/api/daytrade?trade_date={DAY}"
    config_id = int(signed_in.get(path).json()["config"]["config_id"])
    with session_factory()() as db:
        for pnl in (5, None):
            db.add(DaytradeEvent(config_id=config_id, trade_date=DAY, symbol="test",
                                 mode="shadow", event_type="exit", pnl_krw=pnl))
        db.commit()
    summary = signed_in.get(path).json()["summary"]
    assert summary["shadow_day_exits"] == 2 and summary["shadow_day_pnl_krw"] is None
    assert summary["exits"] == 2 and summary["net_pnl_krw"] == "5"
