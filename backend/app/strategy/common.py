"""What every strategy shares: the stops, the quantity and the readings of earlier days.

Nothing here says when to buy. The functions read arrays and numbers and touch no database or broker, so the backtest
and the live watcher call the same code.
"""
import numpy as np
import talib

from ..market.bars import DayBars

__all__ = ["DayBars", "atr_pct", "clamp", "next_traded", "quantity", "stop_pct", "trail_pct", "volume_baseline"]


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def stop_pct(atr_pct: float, p) -> float:
    return clamp(p.stop_atr_mult * atr_pct, p.stop_min, p.stop_max)


def trail_pct(atr_pct: float, p) -> float:
    return clamp(p.trail_atr_mult * atr_pct, p.trail_min, p.trail_max)


def atr_pct(history: list[DayBars], days: int) -> float | None:
    """ATR of the daily bars before today (TA-Lib, Wilder's smoothing) as a percentage of the last close. None with too little history."""
    if len(history) < days + 1:
        return None
    high = np.array([np.nanmax(d.high) for d in history])
    low = np.array([np.nanmin(d.low) for d in history])
    close = np.array([d.close[d.traded()][-1] for d in history])
    value = talib.ATR(high, low, close, timeperiod=days)[-1]
    return None if np.isnan(value) else float(value / close[-1] * 100)


def volume_baseline(history: list[DayBars], days: int) -> np.ndarray | None:
    """Average cumulative volume by minute over the last `days` days. None with too little history."""
    if len(history) < days:
        return None
    return np.mean([np.cumsum(d.volume) for d in history[-days:]], axis=0)


def next_traded(day: DayBars, slot: int) -> int | None:
    later = np.flatnonzero(day.traded()[slot + 1:])
    return int(later[0]) + slot + 1 if len(later) else None


def quantity(budget: float, entry_price: float, stop_price: float, max_order: float, cash: float, p) -> int:
    """Shares that lose risk_pct of the budget at the stop, cut to the largest order and to the cash left."""
    per_share = entry_price - stop_price
    if per_share <= 0:
        return 0
    return max(0, int(min(budget * p.risk_pct / 100 / per_share, max_order / entry_price, cash / entry_price)))
