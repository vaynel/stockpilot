"""Factors: a value uses only its own day and the days before, and the measurement holds a value against what came after."""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from app import factors
from app.models import DailyBar, FactorStat


def frames(closes: dict[str, list[float]], start: date = date(2026, 1, 1)) -> dict[str, pd.DataFrame]:
    """Daily tables where every price of a day is its close and the volume is 1,000."""
    days = [start + timedelta(days=n) for n in range(len(next(iter(closes.values()))))]
    close = pd.DataFrame(closes, index=days, dtype=float)
    return {"open": close.copy(), "high": close.copy(), "low": close.copy(), "close": close.copy(), "volume": close * 0 + 1_000, "turnover": close * 1_000}


def test_a_value_does_not_change_when_later_days_change():
    rising = [100 + n for n in range(80)]
    t = frames({"AAA": rising, factors.MARKET_SYMBOL: [100.0] * 80})
    later = frames({"AAA": rising[:60] + [1.0] * 20, factors.MARKET_SYMBOL: [100.0] * 80})
    for factor in factors.FACTORS:
        first, second = factors.values(factor, t)["AAA"], factors.values(factor, later)["AAA"]
        assert np.allclose(first.iloc[:60], second.iloc[:60], equal_nan=True), factor.key
    assert round(float(factors.values(factors.BY_KEY["mom.roc5"], t)["AAA"].iloc[-1]), 3) == round((179 / 174 - 1) * 100, 3)


def test_the_return_after_a_value_starts_at_the_next_open_and_skips_a_split():
    t = frames({"AAA": [100, 100, 110, 110, 110, 110, 121, 121], "BBB": [100, 100, 100, 50, 50, 50, 50, 50]})
    made = factors.forward_returns(t, horizon=5)
    assert round(float(made["AAA"].iloc[1]), 6) == 10.0   # bought at the open of day 2 (110), sold at the close of day 6 (121)
    assert np.isnan(made["BBB"].iloc[1])                  # the price halves overnight inside the window: a split, not a loss
    assert np.isnan(made["AAA"].iloc[-1])                 # no days left to hold


def test_measurement_finds_a_factor_that_tells_the_days_after(signed_in):
    rng = np.random.default_rng(7)
    # Forty stocks. A stock rises two days after a day of heavy volume, so the volume ratio must show an edge.
    closes, volumes = {}, {}
    for n in range(40):
        strength = rng.uniform(0.5, 3.0, 90)
        step = 1 + np.concatenate([[0.0, 0.0], strength[:-2]]) * 0.004
        closes[f"S{n:02d}"], volumes[f"S{n:02d}"] = list(100 * np.cumprod(step)), strength * 1_000
    t = frames({**closes, factors.MARKET_SYMBOL: [100.0] * 90})
    for symbol, volume in volumes.items():
        t["volume"][symbol] = volume
    good = factors.measure(factors.BY_KEY["vol.ratio20"], t, start=date(2026, 1, 25))
    assert good["ic"] > 0.1 and good["fifths"][4] > good["fifths"][0] and good["day_count"] > 30
    assert [m["month"] for m in good["monthly"]] == sorted(m["month"] for m in good["monthly"])
    # Too few stocks on a day: nothing is measured, and nothing is invented.
    assert factors.measure(factors.BY_KEY["mom.roc5"], frames({"AAA": [100.0] * 60, factors.MARKET_SYMBOL: [100.0] * 60}))["ic"] is None


def test_catalog_api_lists_every_factor_with_its_measurement_and_its_strategies(signed_in):
    from app.db import session_factory
    with session_factory()() as db:
        db.add(FactorStat(factor_key="cond.trend_up", start_date=date(2025, 9, 1), end_date=date(2026, 11, 30), symbol_count=700, day_count=300, horizon_days=5,
                          monthly=[{"month": "2026-10", "ic": 0.4}], condition={"met": 9000, "share_pct": 31.2, "on_pct": 0.5, "off_pct": 0.1, "gap_pct": 0.4, "steady": 0.2}))
        db.add(FactorStat(factor_key="ma.gap20", start_date=date(2025, 9, 1), end_date=date(2026, 11, 30), symbol_count=700, day_count=300, horizon_days=5, ic=0.031, ic_ir=0.2,
                          fifths=[-0.2, 0.0, 0.1, 0.2, 0.5], monthly=[{"month": "2026-10", "ic": 0.02}], turnover_pct=18.5))
        db.add(DailyBar(symbol="AAA", trade_date=date(2026, 11, 30), open_krw=1, high_krw=1, low_krw=1, close_krw=1, volume=1, turnover_krw=1))
        db.commit()
    listed = {f["key"]: f for f in signed_in.get("/api/factors").json()["factors"]}
    assert set(listed) == set(factors.BY_KEY)
    assert listed["ma.gap20"]["stat"]["ic"] == 0.031 and listed["ma.gap20"]["stat"]["spread_pct"] == 0.7
    # A condition of a strategy is a factor of its own kind, with how often it held and what followed.
    assert listed["cond.trend_up"]["kind"] == "condition" and listed["cond.trend_up"]["stat"]["condition"]["gap_pct"] == 0.4 and listed["cond.trend_up"]["stat"]["ic"] is None
    assert [s["key"] for s in listed["cond.trend_up"]["strategies"]] == ["example_high"] and listed["ma.gap20"]["kind"] == "value"
    assert listed["ta.rsi2"]["stat"] is None and listed["ta.rsi2"]["strategies"] == []
    assert signed_in.get("/api/factors/ma.gap20").json()["name"] == "20일 평균과의 거리"
    assert signed_in.get("/api/factors/none").json()["code"] == "factor_not_found"


def test_a_registered_factor_is_listed_used_in_a_rule_and_kept_while_a_strategy_uses_it(signed_in):
    from app.strategy import composed
    from tests.test_builder import rising
    catalog = signed_in.get("/api/factors").json()
    assert {t["formula"] for t in catalog["templates"]} == set(factors.TEMPLATES) and (catalog["period_min"], catalog["period_max"]) == (2, 120)
    made = signed_in.post("/api/factors", json={"name": "7일 수익률", "formula": "roc", "period": 7})
    assert made.status_code == 201, made.text
    assert (made.json()["key"], made.json()["custom"], made.json()["definition_version"], made.json()["stat"], made.json()["unit"]) == ("u.roc.7", True, 1, None, "%")
    # The same name, a name of the catalog, the same formula and period, and what the form can not hold.
    assert signed_in.post("/api/factors", json={"name": "7일 수익률", "formula": "roc", "period": 9}).json()["code"] == "factor_name_taken"
    assert signed_in.post("/api/factors", json={"name": "20일 수익률", "formula": "roc", "period": 9}).json()["code"] == "factor_name_taken"
    assert signed_in.post("/api/factors", json={"name": "다른 이름", "formula": "roc", "period": 7}).json()["code"] == "factor_exists"
    assert signed_in.post("/api/factors", json={"name": "긴 기간", "formula": "roc", "period": 121}).status_code == 422
    assert signed_in.post("/api/factors", json={"name": "모르는 식", "formula": "eval", "period": 5}).status_code == 422
    listed = signed_in.get("/api/factors").json()["factors"]
    assert listed[-1]["key"] == "u.roc.7" and listed[-1]["name"] == "7일 수익률" and len(listed) == len(factors.FACTORS) + 1
    assert signed_in.get("/api/factors/u.roc.7").json()["formula"] == "종가를 7일 전 종가로 나눈 값에서 1을 뺀다"
    assert signed_in.get("/api/factors/u.roc.8").json()["code"] == "factor_not_found"
    # Its value is the formula with that period, and a rule may name it.
    b = factors.Bars(*(np.array([100.0 + n for n in range(30)]),) * 6, np.full(30, np.nan))
    assert round(float(factors.custom("u.roc.7").compute(b)[-1]), 3) == round((129 / 122 - 1) * 100, 3)
    assert factors.custom("u.roc.1") is None and factors.custom("u.roc.07") is None and factors.custom("u.nope.5") is None
    assert "u.roc.7" in {f["key"] for f in signed_in.get("/api/strategies/builder").json()["factors"]}
    built = signed_in.post("/api/strategies", json={"name": "한 주 오른 종목", "rules": [{"factor": "u.roc.7", "op": ">=", "value": 0.5}], "high_days": 20})
    assert built.status_code == 201 and "7일 수익률 0.5% 이상" in built.json()["description"]
    params = composed.Params(rules="u.roc.7>=0.5")
    assert composed.holds(rising(), params) is True and composed.holds(rising(), composed.Params(rules="u.roc.7>=50")) is False
    assert [s["name"] for s in signed_in.get("/api/factors/u.roc.7").json()["strategies"]] == ["한 주 오른 종목"]
    # While a strategy uses it, it stays. A factor of the catalog is never removed.
    assert signed_in.delete("/api/factors/u.roc.7").json()["code"] == "factor_in_use"
    assert signed_in.delete("/api/factors/mom.roc5").json()["code"] == "factor_built_in"
    assert signed_in.delete(f"/api/strategies/{built.json()['strategy_id']}").status_code == 204
    assert signed_in.delete("/api/factors/u.roc.7").status_code == 204 and signed_in.delete("/api/factors/u.roc.7").json()["code"] == "factor_not_found"
    assert len(signed_in.get("/api/factors").json()["factors"]) == len(factors.FACTORS)


def day_bars(day, close, high=None):
    from tests.test_backtest import flat_day
    d = flat_day(day, price=close)
    if high:
        d.high[10] = high
    return d


def test_a_condition_is_measured_against_the_days_it_did_not_hold(signed_in):
    # Forty stocks. A stock that just went back above its 5-day average rises more over the next days.
    rng = np.random.default_rng(11)
    closes = {}
    for n in range(40):
        path, boost = [100.0], 0
        for day in range(1, 90):
            step = rng.normal(0, 0.02) + (0.01 if boost else 0)
            boost = max(boost - 1, 0)
            path.append(path[-1] * (1 + step))
            if day > 6 and path[-2] <= np.mean(path[-6:-1]) and path[-1] > np.mean(path[-5:]):
                boost = 5
        closes[f"S{n:02d}"] = path
    t = frames({**closes, factors.MARKET_SYMBOL: [100.0] * 90})
    found = factors.measure(factors.BY_KEY["cond.reclaimed_ma5"], t, start=date(2026, 1, 25))
    c = found["condition"]
    assert c["gap_pct"] > 1.0 and c["on_pct"] > c["off_pct"] and 0 < c["share_pct"] < 50 and c["met"] > 100
    assert found["ic"] is None and found["fifths"] is None and found["monthly"]
    # A condition that never holds has nothing to compare, and says so.
    flat = frames({**{f"F{n:02d}": [100.0] * 60 for n in range(40)}, factors.MARKET_SYMBOL: [100.0] * 60})
    assert factors.measure(factors.BY_KEY["cond.fell_hard"], flat)["condition"] is None


def test_new_alpha_and_flow_factors_compute_without_lookahead():
    from app.strategy import composed

    n = 50
    rng = np.random.default_rng(9)
    close = 10_000.0 * np.cumprod(1 + rng.normal(0.001, 0.015, n))
    open_ = close * (1 + rng.normal(0, 0.005, n))
    high = np.maximum(open_, close) * 1.01
    low = np.minimum(open_, close) * 0.99
    vol = 1_000.0 * rng.uniform(0.5, 2.5, n)
    turn = close * vol
    f_net = np.array([10.0 if i % 4 != 0 else -5.0 for i in range(n)])
    i_net = np.array([-4.0] * n)
    b1 = factors.Bars(open_, high, low, close, vol, turn, np.full(n, 100.0), f_net, i_net)
    # Perturb the last 10 days: the first 40 days of every new factor must stay identical.
    c2 = close.copy()
    c2[40:] *= 0.5
    f2 = f_net.copy()
    f2[40:] = -999.0
    b2 = factors.Bars(open_, high, low, c2, vol, turn, np.full(n, 100.0), f2, i_net)
    new_ohlcv = ("vol.ret_v_corr20", "vol.pv_corr20", "vola.skew20", "micro.ibs5", "micro.overnight5", "vol.dollar_mom20")
    new_flow = ("flow.for_minus_inst5", "flow.inst5", "flow.for5", "flow.for_streak")
    for key in (*new_ohlcv, *new_flow):
        v1, v2 = factors.BY_KEY[key].compute(b1), factors.BY_KEY[key].compute(b2)
        assert np.isfinite(v1[-1]), key
        assert np.allclose(v1[:40], v2[:40], equal_nan=True), key
    # Streak counts consecutive positive foreign net-buy days accurately (last 3 days: i=47,48=neg,49=pos -> 1).
    assert factors.BY_KEY["flow.for_streak"].compute(b1)[-1] == 1.0
    # OHLCV alpha factors are usable in composed strategy builder; flow-only factors are excluded cleanly.
    usable = composed.usable()
    for key in new_ohlcv:
        assert key in usable, key
    for key in new_flow:
        assert key not in usable, key
