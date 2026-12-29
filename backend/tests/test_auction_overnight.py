"""Unit tests for KRX call-auction overnight backtest engine mode and auction scheduler."""
import importlib.util
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path

import numpy as np
import pytest

from app.backtest import engine
from app.market.bars import SLOTS, DayBars
from app.trading import auction


def _make_day(day: date, open_px: float, high_px: float, low_px: float, close_1519: float, close_1530: float | None = None, vol_per_bar: float = 5000.0) -> DayBars:
    o = np.full(SLOTS, np.nan)
    h = np.full(SLOTS, np.nan)
    l = np.full(SLOTS, np.nan)
    c = np.full(SLOTS, np.nan)
    v = np.zeros(SLOTS)
    for s in range(0, 380, 10):
        o[s] = open_px if s == 0 else close_1519
        h[s] = high_px if s == 60 else max(o[s], close_1519)
        l[s] = low_px if s == 300 else min(o[s], close_1519)
        c[s] = close_1519
        v[s] = vol_per_bar
    if close_1530 is not None:
        o[390] = h[390] = l[390] = c[390] = close_1530
        v[390] = vol_per_bar * 5
    return DayBars(day, o, h, l, c, v)


def _history(n: int = 25, base_px: float = 20000.0, range_pct: float = 0.04) -> list[DayBars]:
    out = []
    for i in range(n):
        d = date(2026, 1, 1 + (i % 28))
        hi = base_px * (1 + range_pct / 2)
        lo = base_px * (1 - range_pct / 2)
        out.append(_make_day(d, base_px, hi, lo, base_px, base_px, vol_per_bar=5000.0))
    return out


def test_call_auction_window_guard():
    assert auction.in_call_auction(time(8, 55)) is True
    assert auction.in_call_auction(time(15, 25)) is True
    # The match may come 30 seconds late.
    assert auction.in_call_auction(time(15, 30, 9)) is True and auction.in_call_auction(time(15, 32)) is False
    assert auction.in_call_auction(time(10, 30)) is False
    assert auction.in_call_auction(time(15, 15)) is False


def test_backtest_engine_auction_mode_zero_spread_and_next_open():
    @dataclass(frozen=True)
    class _P:
        hold_days: int = 1
        exit_time: str = "09:00"
        be_activate_pct: float = 0.0
        step2_activate_pct: float = 0.0
        step2_trail_pct: float = 0.0

    d0 = _make_day(date(2026, 2, 2), 20000, 20200, 19600, 19620, close_1530=19700)
    d1 = _make_day(date(2026, 2, 3), 20000, 20100, 19900, 20050, close_1530=20050)
    cand = engine.Candidate(
        day=d0,
        symbol="229200",
        signal=370,
        entry=390,
        line=19620.0,
        stop=5.0,
        trail=0.0,
        later=[d1],
        early_exit_slot=0,
        score=0.95,
        entry_price_override=19700.0,
        vol_scale=0.5,
        auction_mode=True,
    )
    acct = engine.Account(budget_krw=1_000_000, max_order_krw=500_000, max_positions=2, fee_pct=0.015, slippage_pct=0.05, tax_pct=0.0)
    fills = engine.simulate([cand], _P(), acct)
    row = fills.loc[0]
    # Zero spread slippage: exact 15:30 closing auction entry and next-day 09:00 opening auction exit.
    assert row["entry_price"] == pytest.approx(19700.0, abs=1e-6)
    assert row["exit_price"] == pytest.approx(20000.0, abs=1e-6)
    expected_pnl = (20000.0 - 19700.0) - (20000.0 + 19700.0) * 0.00015
    assert row["pnl"] == pytest.approx(expected_pnl, abs=0.05)


def test_private_etf_auction_overnight_module_when_present():
    path = Path("/srv/stockpilot-strategies/etf_auction_overnight.py")
    if not path.exists():
        pytest.skip("private strategy file not present in CI")
    spec = importlib.util.spec_from_file_location("app.strategy.etf_auction_overnight", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    p = mod.Params()
    p.check()
    hist = _history(25, base_px=20000.0, range_pct=0.04)

    # Weak 15:19 close triggers regardless of 15:30 print (zero lookahead)
    d_ok = _make_day(date(2026, 2, 2), 19900, 20000, 19600, 19620, close_1530=20200)
    sig = mod.find_entry(d_ok, hist, p)
    assert sig is not None and sig[0] < 380 and sig[1] == 19620.0
    assert mod.entry_score(d_ok, hist, p) > 0.90

    # Strong 15:19 close must NOT trigger even if 15:30 crashes
    d_hi = _make_day(date(2026, 2, 3), 19900, 20000, 19600, 19960, close_1530=19500)
    assert mod.find_entry(d_hi, hist, p) is None

    # Panic crash day (> 4% drop from open) is skipped
    d_crash = _make_day(date(2026, 2, 4), 20000, 20000, 19000, 19050, close_1530=19050)
    assert mod.find_entry(d_crash, hist, p) is None

    scale = mod.vol_scale(hist, p)
    assert 0.3 < scale < 0.7
