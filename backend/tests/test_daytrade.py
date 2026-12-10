"""Unit and API tests for WebSocket daytrading (kis_ws parser, engines, and /api/daytrade)."""
from app.realtime.engine import OrBreakoutEngine, SymbolBaseline, VwapMomentumEngine, build_engine
from app.realtime.kis_ws import Tick, parse_h0stcnt0
from tests.test_trading import desk  # noqa: F401


def _make_h0stcnt0_frame(symbol: str = "091160", hhmmss: str = "093005", price: int = 50500, ask1: int = 50505, bid1: int = 50500, halted: str = "N") -> str:
    cols = ["0"] * 46
    cols[0] = symbol
    cols[1] = hhmmss
    cols[2] = str(price)
    cols[7] = "50000"
    cols[8] = str(price)
    cols[9] = "49800"
    cols[10] = str(ask1)
    cols[11] = str(bid1)
    cols[12] = "120"
    cols[13] = "55000"
    cols[35] = halted
    return "0|H0STCNT0|001|" + "^".join(cols)


def test_parse_h0stcnt0_normal_and_halted():
    ticks = parse_h0stcnt0(_make_h0stcnt0_frame("122630", "091502", 58200, 58205, 58200, "N"))
    assert len(ticks) == 1
    t = ticks[0]
    assert t.symbol == "122630" and t.price == 58200.0 and t.ask1 == 58205.0 and t.bid1 == 58200.0 and not t.halted

    halted = parse_h0stcnt0(_make_h0stcnt0_frame("122630", "091503", 58200, 58205, 58200, "Y"))
    assert halted[0].halted is True


def test_orb_engine_breakout_stop_and_eod():
    base = [SymbolBaseline("091160", "KODEX 반도체", 50000.0, 2.5, 500.0, 49000.0, True)]
    params = {
        "or_minutes": 15,
        "gap_min_pct": -1.0,
        "gap_max_pct": 2.0,
        "chase_pct": 0.6,
        "entry_until": "11:00",
        "exit_time": "15:20",
        "stop_min": 1.5,
        "stop_max": 1.5,
        "stop_atr_mult": 1.0,
        "trail_atr_mult": 0.0,
        "risk_pct": 2.0,
    }
    eng = OrBreakoutEngine(params, budget_krw=3_000_000, max_positions=3, baselines=base)

    # Opening range ticks (09:00 .. 09:14): OR high = 50,500, OR low = 50,000
    assert eng.on_tick(Tick("091160", "090010", 50100, 50100, 50200, 50000, 50105, 50100, 10, 100, False, 0.0), "09:00:10") == []
    assert eng.on_tick(Tick("091160", "091000", 50400, 50100, 50500, 50000, 50405, 50400, 10, 500, False, 0.0), "09:10:00") == []

    # 09:15 breakout above 50,500 -> triggers entry at ask1 = 50,555 (within +0.6% chase limit 50,803)
    evs = eng.on_tick(Tick("091160", "091505", 50550, 50100, 50550, 50000, 50555, 50550, 50, 900, False, 0.0), "09:15:05")
    assert len(evs) == 1 and evs[0].kind == "entry" and evs[0].reason == "or_breakout" and evs[0].qty > 0
    assert eng.states["091160"].state == "holding"

    # 15:20 forced exit
    ex = eng.on_tick(Tick("091160", "152000", 51200, 50100, 51300, 50000, 51205, 51200, 20, 9000, False, 0.0), "15:20:00")
    assert len(ex) == 1 and ex[0].kind == "exit" and ex[0].reason == "time_1520" and (ex[0].pnl_krw or 0) > 0
    assert eng.states["091160"].state == "done"


def test_vwap_momentum_engine_afternoon_breakout_and_skip():
    base = [
        SymbolBaseline("091160", "KODEX 반도체", 50000.0, 2.5, 500.0, 49000.0, True),
        SymbolBaseline("305720", "KODEX 2차전지산업", 20000.0, 2.5, 400.0, 19500.0, True),
    ]
    params = {
        "entry_from": "12:30",
        "entry_until": "14:30",
        "min_morning_ret_pct": 0.3,
        "vwap_hold_pct": 65.0,
        "gap_min_pct": -1.5,
        "gap_max_pct": 2.0,
        "chase_pct": 0.6,
        "exit_time": "15:20",
        "stop_min": 1.5,
        "stop_max": 1.5,
        "stop_atr_mult": 1.0,
        "trail_atr_mult": 0.0,
        "risk_pct": 0.4,
    }
    eng = build_engine("etf_ws_vwap_mom", params, budget_krw=1_000_000, max_positions=3, baselines=base)
    assert isinstance(eng, VwapMomentumEngine)
    assert eng.line_label == "VWAP 강세 고점 (12:30)"

    # 091160 stays strongly above VWAP all morning (open 50,000, VWAP ~50,300, morning high 50,600)
    assert eng.on_tick(Tick("091160", "090500", 50200, 50000, 50250, 50000, 50205, 50200, 100, 1000, False, 0.0, 50_100_000), "09:05:00") == []
    assert eng.on_tick(Tick("091160", "100000", 50450, 50000, 50500, 50000, 50455, 50450, 100, 5000, False, 0.0, 251_500_000), "10:00:00") == []
    assert eng.on_tick(Tick("091160", "122000", 50550, 50000, 50600, 50000, 50555, 50550, 100, 10000, False, 0.0, 503_500_000), "12:20:00") == []

    # 305720 stays weak below open/VWAP all morning -> should be skipped at 12:30
    assert eng.on_tick(Tick("305720", "090500", 19900, 20000, 20050, 19850, 19905, 19900, 100, 1000, False, 0.0, 19_950_000), "09:05:00") == []
    assert eng.on_tick(Tick("305720", "122000", 19850, 20000, 20050, 19800, 19855, 19850, 100, 5000, False, 0.0, 99_600_000), "12:20:00") == []
    assert eng.on_tick(Tick("305720", "123100", 20100, 20000, 20100, 19800, 20105, 20100, 100, 5500, False, 0.0, 109_600_000), "12:31:00") == []
    assert eng.states["305720"].state == "skipped" and eng.states["305720"].skip_reason == "weak_morning"

    # 12:35 breakout above morning high 50,600 on 091160 -> triggers vwap_mom_breakout entry
    evs = eng.on_tick(Tick("091160", "123500", 50650, 50000, 50650, 50000, 50655, 50650, 100, 11000, False, 0.0, 554_150_000), "12:35:00")
    assert len(evs) == 1 and evs[0].kind == "entry" and evs[0].reason == "vwap_mom_breakout" and evs[0].qty > 0
    assert eng.states["091160"].state == "holding"

    # 15:20 forced EOD exit
    ex = eng.on_tick(Tick("091160", "152000", 51400, 50000, 51500, 50000, 51405, 51400, 50, 20000, False, 0.0, 1_015_000_000), "15:20:00")
    assert len(ex) == 1 and ex[0].kind == "exit" and ex[0].reason == "time_1520" and (ex[0].pnl_krw or 0) > 0
    assert eng.states["091160"].state == "done"


def test_daytrade_api_default_and_config_validation(signed_in):
    res = signed_in.get("/api/daytrade")
    assert res.status_code == 200
    body = res.json()
    assert body["config"]["enabled"] is False
    assert body["config"]["mode"] == "shadow"
    assert body["session"]["ws_connected"] is False

    # Enabling without account/version/group must be rejected cleanly with 422
    bad = signed_in.put(
        "/api/daytrade/config",
        json={"enabled": True, "mode": "shadow", "account_id": None, "version_id": None, "watch_group_id": None, "budget_krw": 1000000, "max_positions": 3},
    )
    assert bad.status_code == 422

    # Saving disabled shadow budget update succeeds
    ok = signed_in.put(
        "/api/daytrade/config",
        json={"enabled": False, "mode": "shadow", "account_id": None, "version_id": None, "watch_group_id": None, "budget_krw": 2000000, "max_positions": 4},
    )
    assert ok.status_code == 200
    assert ok.json()["budget_krw"] == "2000000" and ok.json()["max_positions"] == 4

    ev = signed_in.get("/api/daytrade/events")
    assert ev.status_code == 200 and ev.json()["events"] == []


def test_load_active_setup_requires_passed_version_and_respects_assignment_precedence(desk, monkeypatch):
    from types import SimpleNamespace
    from app.backtest import service as bt_service
    from app.models import DaytradeConfig, Strategy, StrategyAssignment, StrategyVersion, WatchGroup, WatchItem
    from app.realtime import runner

    db, account = desk
    stub = SimpleNamespace(KEY="test_ws_orb", EXECUTION_MODE="ws_daytrade")
    monkeypatch.setitem(bt_service.STRATEGIES, "test_ws_orb", stub)

    strat = Strategy(key="test_ws_orb", name="테스트 단타", description="stub")
    ver_untested = StrategyVersion(version_no=1, params={}, status="untested")
    ver_passed = StrategyVersion(version_no=2, params={}, status="passed")
    strat.versions.extend([ver_untested, ver_passed])
    group = WatchGroup(user_id=account.user_id, name="단타 테스트")
    group.items.append(WatchItem(symbol="091160", name="KODEX 반도체"))
    db.add_all([strat, group])
    db.flush()

    cfg = DaytradeConfig(
        user_id=account.user_id,
        enabled=True,
        mode="live",
        account_id=account.account_id,
        version_id=ver_untested.version_id,
        watch_group_id=group.group_id,
        budget_krw=1_000_000,
        max_positions=2,
    )
    db.add(cfg)
    db.commit()

    # Legacy live config with untested version must not load.
    _, _, specs = runner._load_active_setup()
    assert specs == []

    # Legacy shadow config allows untested version for dry-run verification.
    cfg.mode = "shadow"
    db.commit()
    _, _, specs = runner._load_active_setup()
    assert len(specs) == 1 and specs[0].assignment_id is None and specs[0].version_id == ver_untested.version_id

    # Legacy live config loads once version is passed.
    cfg.mode = "live"
    cfg.version_id = ver_passed.version_id
    db.commit()
    _, _, specs = runner._load_active_setup()
    assert len(specs) == 1 and specs[0].assignment_id is None and specs[0].version_id == ver_passed.version_id

    # An enabled ws_daytrade assignment whose version lost `passed` must be skipped and must NOT fall back to legacy cfg.
    assign = StrategyAssignment(
        account_id=account.account_id,
        version_id=ver_untested.version_id,
        watch_group_id=group.group_id,
        budget_krw=500_000,
        max_positions=1,
        enabled=True,
    )
    db.add(assign)
    db.commit()
    _, _, specs = runner._load_active_setup()
    assert specs == []

    # Once the assignment's version passes, the assignment itself loads.
    ver_untested.status = "passed"
    db.commit()
    _, _, specs = runner._load_active_setup()
    assert len(specs) == 1 and specs[0].assignment_id == assign.assignment_id


def test_daytrade_config_plans_enforce_budget_and_max_positions_in_gate(desk, fake, monkeypatch):
    from types import SimpleNamespace
    from app.backtest import service as bt_service
    from app.models import DaytradeConfig, OrderIntent, Strategy, StrategyVersion, TradePlan
    from app.trading import executor
    from tests.test_trading import plan_of

    db, account = desk
    stub = SimpleNamespace(KEY="test_ws_orb_gate", EXECUTION_MODE="ws_daytrade")
    monkeypatch.setitem(bt_service.STRATEGIES, "test_ws_orb_gate", stub)

    strat = Strategy(key="test_ws_orb_gate", name="테스트 단타 게이트", description="stub")
    ver = StrategyVersion(version_no=1, params={}, status="passed")
    strat.versions.append(ver)
    db.add(strat)
    db.flush()

    cfg = DaytradeConfig(
        user_id=account.user_id,
        enabled=True,
        mode="live",
        account_id=account.account_id,
        version_id=ver.version_id,
        budget_krw=300_000,
        max_positions=2,
    )
    db.add(cfg)
    db.commit()

    def try_buy(symbol: str, qty: int, price: int):
        plan = plan_of(db, account, symbol=symbol, assignment_id=None, version_id=ver.version_id)
        intent = executor.new_intent(db, plan, "entry", qty, price)
        db.commit()
        status = executor.send(db, intent.intent_id)
        return status, db.get(OrderIntent, intent.intent_id).hold_reason

    # 200,000 fits inside 300,000 budget.
    assert try_buy("000660", 2, 100_000) == ("accepted", None)
    # Next 200,000 would exceed 300,000 budget.
    assert try_buy("035420", 2, 100_000) == ("held", "over_budget")

    # Raise budget, lower max_positions to 1 -> blocked by max_positions.
    cfg.budget_krw = 1_000_000
    cfg.max_positions = 1
    db.commit()
    assert try_buy("005380", 1, 100_000) == ("held", "max_positions")

    # Switching config to shadow drops new entries cleanly as assignment_off.
    cfg.mode = "shadow"
    db.commit()
    assert try_buy("051910", 1, 100_000) == ("cancelled", "assignment_off")
    assert [r["pdno"] for r in fake.placed] == ["000660"]
