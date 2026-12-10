from datetime import date, timedelta

import numpy as np
import pytest

from app.backtest import engine, service
from app.market import bars
from app.market.bars import SLOTS, DayBars, slot_of
from app.strategy import common as sb
from app.strategy import example_high, example_range

P = example_range.Params()


def flat_day(day: date, price: float = 10_000, volume: float = 100) -> DayBars:
    """A quiet day: every minute trades at one price with the same volume."""
    full = np.full(SLOTS, float(price))
    return DayBars(day, full.copy(), full.copy(), full.copy(), full.copy(), np.full(SLOTS, float(volume)))


def history(days: int = 30, end: date = date(2026, 11, 2)) -> list[DayBars]:
    # A daily range of 4% around 10,000 gives an ATR ratio of 4%.
    out = []
    for n in range(days, 0, -1):
        d = flat_day(end - timedelta(days=n))
        d.high[10], d.low[20] = 10_200, 9_800
        out.append(d)
    return out


def breakout_day(day: date = date(2026, 11, 2)) -> DayBars:
    """Opens at 10,000 with a range high of 10,050, breaks out at 09:10 on heavy volume and climbs to 10,600."""
    d = flat_day(day)
    d.high[:5] = 10_050
    d.volume[10] = 100_000
    for slot in range(10, SLOTS):
        price = min(10_100 + (slot - 10) * 10, 10_600)
        d.open[slot] = d.high[slot] = d.low[slot] = d.close[slot] = price
    return d


def test_stop_and_trail_follow_the_atr_within_bounds():
    assert (sb.stop_pct(4.0, P), sb.trail_pct(4.0, P)) == (4.0, 3.0)
    assert (sb.stop_pct(11.2, P), sb.trail_pct(11.2, P)) == (6.0, 6.0)
    assert (sb.stop_pct(1.0, P), sb.trail_pct(1.0, P)) == (2.0, 1.5)
    assert round(sb.atr_pct(history(), P.atr_days), 2) == 4.0 and sb.atr_pct(history(10), P.atr_days) is None


def one_trade(day: DayBars, stop: float = 4.0, trail: float = 3.0):
    """vectorbt replays one share bought at 09:11. Returns (minute of the sale, price per share before slippage)."""
    candidate = engine.Candidate(day, "AAA111", 10, 11, 10_050, stop, trail)
    fill = engine.simulate([candidate], P, engine.Account(slippage_pct=0, fee_pct=0)).loc[0]
    return int(fill.exit), float(fill.exit_price), candidate.close_slot


def test_exit_by_trailing_stop_fixed_stop_and_closing_time():
    exit_slot, price, close_slot = one_trade(breakout_day())
    assert (exit_slot, price) == (slot_of("15:30") if close_slot == slot_of("15:30") else slot_of("15:20"), 10_600.0) and exit_slot == close_slot
    # The price falls inside 10:40 to 3.5% under the highest price: the trailing stop of 3% sells there, at its own level.
    fading = breakout_day()
    fading.low[100] = 10_600 * 0.965
    exit_slot, price, _ = one_trade(fading)
    assert exit_slot == 100 and price == pytest.approx(10_600 * 0.97)
    # A trail wider than the stop leaves the fixed stop in charge: 4% under the entry price of 10,110.
    falling = breakout_day()
    falling.low[30] = 9_600
    exit_slot, price, _ = one_trade(falling, stop=4.0, trail=9.0)
    assert exit_slot == 30 and price == pytest.approx(10_110 * 0.96)
    # A day whose bars end before the closing time is sold at the last price known.
    short = breakout_day()
    for series in (short.open, short.high, short.low, short.close):
        series[slot_of("15:10"):] = np.nan
    exit_slot, price, close_slot = one_trade(short)
    assert (exit_slot, price) == (slot_of("15:09"), 10_600.0) and close_slot == exit_slot


def test_quantity_is_cut_by_risk_order_size_and_cash():
    assert sb.quantity(1_000_000, 10_000, 9_600, 300_000, 1_000_000, P) == 18    # 7,500 of risk over 400 a share
    assert sb.quantity(1_000_000, 10_000, 9_900, 300_000, 1_000_000, P) == 30    # the largest order
    assert sb.quantity(1_000_000, 10_000, 9_900, 300_000, 50_000, P) == 5        # the cash left
    assert sb.quantity(1_000_000, 400_000, 384_000, 300_000, 1_000_000, P) == 0  # one share costs more than an order may


@pytest.fixture
def stored_bars(monkeypatch):
    """Two stocks with the same breakout on 2 November. Elasticsearch is not asked."""
    days = {"AAA111": history() + [breakout_day()], "BBB222": history() + [breakout_day()], "CCC333": history() + [flat_day(date(2026, 11, 2))]}
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [d for d in days.get(symbol, []) if start <= d.day <= end])
    return days


def test_engine_trades_the_breakout_and_counts_what_it_skipped(stored_bars):
    account = engine.Account(budget_krw=1_000_000, max_order_krw=300_000, max_positions=1)
    result = engine.run(["AAA111", "BBB222", "CCC333"], date(2026, 11, 2), date(2026, 11, 2), P, account, strategy=example_range)
    assert [(t.symbol, t.signal_at, t.entry_at, t.exit_at, t.exit_reason, t.qty) for t in result.trades] == [("AAA111", "09:10", "09:11", "15:20", "time", 18)]
    assert result.skipped == {"positions": 1}
    trade = result.trades[0]
    cost, proceeds = 10_110 * 1.0005 * 18, 10_600 * 0.9995 * 18
    assert trade.net_pnl_krw == pytest.approx(proceeds - cost - (cost + proceeds) * 0.00015 - proceeds * 0.002, abs=0.01)
    # The supply filter leaves only the stocks allowed that day.
    only = engine.run(["AAA111", "BBB222"], date(2026, 11, 2), date(2026, 11, 2), P, account, allowed=lambda day, symbol: symbol == "BBB222", strategy=example_range)
    assert [t.symbol for t in only.trades] == ["BBB222"]
    # What narrows the stocks is known from a time of day. The 09:10 signal is too early for a list made at 09:30:
    # the first signal from 09:31 is used, at the higher price of that minute.
    late = engine.run(["BBB222"], date(2026, 11, 2), date(2026, 11, 2), P, account, allowed=lambda day, symbol: True, allowed_from="09:31", strategy=example_range)
    assert [(t.signal_at, t.entry_at) for t in late.trades] == [("09:31", "09:32")] and late.trades[0].entry_price > result.trades[0].entry_price


def own(client):
    return next(s for s in client.get("/api/strategies").json()["strategies"] if s["key"] == "example_range")


def test_backtest_request_verdict_and_version_status(signed_in, stored_bars, monkeypatch):
    monkeypatch.setattr(service, "start", service.execute)
    listed = signed_in.get("/api/strategies").json()
    strategy = next(s for s in listed["strategies"] if s["key"] == "example_range")
    version = strategy["versions"][0]
    assert (strategy["key"], version["version_no"], version["status"], version["params"]["or_minutes"]) == ("example_range", 1, "untested", 5)
    body = {"version_id": version["version_id"], "start_date": "2026-11-02", "end_date": "2026-11-02", "universe": {"kind": "symbols", "symbols": ["AAA111", "BBB222"]}}
    research = signed_in.post("/api/backtests", json=body)
    assert research.status_code == 202, research.text
    run = signed_in.get(f"/api/backtests/{research.json()['run_id']}").json()
    assert (run["status"], run["metrics"]["trades"], run["verdict"], len(run["trades"]), len(run["daily"])) == ("succeeded", 2, "failed", 2, 1)
    assert {r["name"]: r["passed"] for r in run["verdict_detail"]} == {"min_trades": False, "min_return_pct": True, "min_profit_factor": True, "max_drawdown_pct": True}
    # A research run leaves the version as it was. A formal run writes its verdict on the version.
    assert own(signed_in)["versions"][0]["status"] == "untested"
    formal = signed_in.post("/api/backtests", json={**body, "purpose": "formal", "criteria": {"min_trades": 2}})
    assert signed_in.get(f"/api/backtests/{formal.json()['run_id']}").json()["verdict"] == "passed"
    assert own(signed_in)["versions"][0]["status"] == "passed"
    assert [b["purpose"] for b in signed_in.get("/api/backtests").json()["backtests"]] == ["formal", "research"]
    assert signed_in.post("/api/backtests", json={**body, "universe": {"kind": "symbols", "symbols": []}}).json()["code"] == "universe_empty"
    # Two wide universes are made by the server: every stock of the investor's watch groups, and every stock that has minute bars.
    assert signed_in.post("/api/backtests", json={**body, "universe": {"kind": "watch_all"}}).json()["code"] == "universe_empty"
    group = signed_in.post("/api/watch-groups", json={"name": "둘"}).json()["group_id"]
    from app.db import session_factory
    from app.models import Stock
    with session_factory()() as db:
        db.add_all([Stock(symbol=symbol, name=symbol, market="KOSPI") for symbol in ("AAA111", "BBB222")])
        db.commit()
    assert signed_in.post(f"/api/watch-groups/{group}/items", json={"symbols": ["AAA111", "BBB222"]}).status_code == 200
    wide = signed_in.post("/api/backtests", json={**body, "universe": {"kind": "watch_all"}}).json()
    assert wide["universe"] == {"kind": "watch_all", "name": "관심종목 전체", "symbol_count": 2}
    monkeypatch.setattr(bars, "symbols", lambda today: ["AAA111", "BBB222", "CCC333"])
    every = signed_in.post("/api/backtests", json={**body, "universe": {"kind": "bars_all"}}).json()
    assert every["universe"] == {"kind": "bars_all", "name": "분봉이 있는 전체 종목", "symbol_count": 3}
    assert signed_in.get("/api/strategies").json()["bar_symbol_count"] == 3
    assert signed_in.post("/api/backtests", json={**body, "start_date": "2026-11-03"}).json()["code"] == "invalid_period"


def test_new_version_from_changed_numbers(signed_in):
    strategy = own(signed_in)
    path = f"/api/strategies/{strategy['strategy_id']}/versions"
    made = signed_in.post(path, json={"params": {"chase_pct": 3, "or_minutes": 15}, "note": "추격 상한을 줄임"})
    assert made.status_code == 201 and (made.json()["version_no"], made.json()["status"], made.json()["params"]["chase_pct"], made.json()["params"]["or_minutes"]) == (2, "untested", 3.0, 15)
    assert signed_in.post(path, json={"params": {"chase_pct": 3, "or_minutes": 15}}).json()["code"] == "version_exists"
    assert signed_in.post(path, json={"params": {"chase_rate": 3}}).json()["code"] == "invalid_params"


def test_a_second_strategy_has_its_own_rules_and_numbers(stored_bars, signed_in, monkeypatch):
    ph = example_high
    monkeypatch.setattr(service, "start", service.execute)
    past, day = history(), breakout_day()
    # Yesterday's high is 10,200. The day passes it at the close of 09:20 (10,200 is not above, 10,210 is).
    assert ph.find_entry(day, past, ph.Params()) == (21, 10_200.0)
    assert ph.find_entry(day, past, ph.Params(entry_from="10:00")) == (60, 10_200.0)
    assert ph.find_entry(flat_day(date(2026, 11, 2)), past, ph.Params()) is None
    result = engine.run(["AAA111"], date(2026, 11, 2), date(2026, 11, 2), ph.Params(), engine.Account(), strategy=ph)
    assert [(t.signal_at, t.entry_at, t.exit_reason) for t in result.trades] == [("09:21", "09:22", "time")]
    # Every strategy is listed, each with its own numbers, and a run uses the rules of its version.
    listed = {s["key"]: s for s in signed_in.get("/api/strategies").json()["strategies"]}
    assert {"example_range", "example_high"} <= set(listed) and "or_minutes" not in listed["example_high"]["versions"][0]["params"]
    body = {"version_id": listed["example_high"]["versions"][0]["version_id"], "start_date": "2026-11-02", "end_date": "2026-11-02", "universe": {"kind": "symbols", "symbols": ["AAA111"]}}
    run = signed_in.get(f"/api/backtests/{signed_in.post('/api/backtests', json=body).json()['run_id']}").json()
    assert (run["strategy_name"], run["trades"][0]["entry_at"]) == ("예시 고가 돌파", "09:22")
    wrong = signed_in.post(f"/api/strategies/{listed['example_high']['strategy_id']}/versions", json={"params": {"entry_from": "15:00"}})
    assert wrong.json()["code"] == "invalid_params"


def test_breakeven_and_two_step_profit_lock_exits():
    # Entry at 10,000 (slot 11). Stop is 5% (9,500), base trail is disabled (0).
    class ProfitParams:
        hold_days = 0
        exit_time = "15:20"
        be_activate_pct = 3.0
        step2_activate_pct = 10.0
        step2_trail_pct = 4.0

    # 1) Climbs +3.5% (10,350) at slot 20, holds above breakeven until slot 30 dips to 9,950 -> exits at +0.35% (10,035).
    be_day = flat_day(date(2026, 11, 2), price=10_000)
    for arr in (be_day.open, be_day.high, be_day.low, be_day.close):
        arr[20:30] = 10_350
    be_day.open[30], be_day.high[30], be_day.low[30], be_day.close[30] = 10_200, 10_200, 9_950, 9_980
    cand = engine.Candidate(be_day, "AAA111", 10, 11, 10_000, stop=5.0, trail=0.0)
    fill = engine.simulate([cand], ProfitParams(), engine.Account(slippage_pct=0, fee_pct=0)).loc[0]
    assert int(fill.exit) == 30 and float(fill.exit_price) == pytest.approx(10_000 * (1 + sb.BE_BUFFER_PCT / 100))

    # 2) Climbs +12% (11,200) -> step-2 4% trail activates (10,752); a dip to 10,700 at slot 30 exits at 10,752.
    s2_day = flat_day(date(2026, 11, 2), price=10_000)
    for arr in (s2_day.open, s2_day.high, s2_day.low, s2_day.close):
        arr[20:30] = 11_200
    s2_day.open[30], s2_day.high[30], s2_day.low[30], s2_day.close[30] = 11_000, 11_000, 10_700, 10_720
    cand2 = engine.Candidate(s2_day, "AAA111", 10, 11, 10_000, stop=5.0, trail=0.0)
    fill2 = engine.simulate([cand2], ProfitParams(), engine.Account(slippage_pct=0, fee_pct=0)).loc[0]
    assert int(fill2.exit) == 30 and float(fill2.exit_price) == pytest.approx(11_200 * 0.96)

    # 3) Never reaches +3% -> breakeven does not arm, fixed stop at 9,500 governs.
    loss_day = flat_day(date(2026, 11, 2), price=10_000)
    loss_day.high[20] = 10_200
    loss_day.low[30], loss_day.close[30] = 9_450, 9_460
    cand3 = engine.Candidate(loss_day, "AAA111", 10, 11, 10_000, stop=5.0, trail=0.0)
    fill3 = engine.simulate([cand3], ProfitParams(), engine.Account(slippage_pct=0, fee_pct=0)).loc[0]
    assert int(fill3.exit) == 30 and float(fill3.exit_price) == pytest.approx(9_500.0)


def test_other_user_cannot_touch_private_composed_strategy(client, fake):
    from app.security import hash_password
    from app.db import session_factory
    from app.models import StrategyVersion, User
    from tests.test_accounts import KIS

    # User A builds a composed strategy.
    assert client.post("/api/users", json={"username": "owner_a", "password": "long-enough-password"}).status_code == 201
    built = client.post(
        "/api/strategies",
        json={"name": "내 조합 전략", "rules": [{"factor": "cond.trend_up"}], "high_days": 20, "hold_days": 0},
    )
    assert built.status_code == 201, built.text
    strategy_id = built.json()["strategy_id"]
    version_id = built.json()["version_id"]
    with session_factory()() as db:
        db.get(StrategyVersion, int(version_id)).status = "passed"
        db.add(User(login_name="owner_b", password_hash=hash_password("long-enough-password")))
        db.commit()

    # Log in as User B.
    assert client.delete("/api/sessions/current").status_code == 204
    assert client.post("/api/sessions", json={"username": "owner_b", "password": "long-enough-password"}).status_code == 201

    # User B must not add versions to, backtest, or assign User A's composed strategy.
    v_res = client.post(f"/api/strategies/{strategy_id}/versions", json={"params": {"chase_pct": 2.0}})
    assert v_res.status_code == 404 and v_res.json()["code"] == "strategy_not_found"

    bt_res = client.post(
        "/api/backtests",
        json={
            "version_id": version_id,
            "start_date": "2026-11-02",
            "end_date": "2026-11-02",
            "universe": {"kind": "symbols", "symbols": ["005930"]},
        },
    )
    assert bt_res.status_code == 404 and bt_res.json()["code"] == "version_not_found"

    acct_id = client.post("/api/accounts", json=KIS).json()["account_id"]
    assign_res = client.post(
        "/api/assignments",
        json={"account_id": acct_id, "version_id": version_id, "universe": "bars_all", "budget_krw": 1_000_000, "max_positions": 1},
    )
    assert assign_res.status_code == 404 and assign_res.json()["code"] == "version_not_found"
