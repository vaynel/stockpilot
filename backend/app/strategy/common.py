"""What every strategy shares: the stops, the quantity and the readings of earlier days.

Nothing here says when to buy. The functions read arrays and numbers and touch no database or broker, so the backtest
and the live watcher call the same code.
"""
import numpy as np
import talib

from ..market.bars import DayBars

__all__ = [
    "BE_BUFFER_PCT", "DayBars", "atr_pct", "clamp", "exit_stop_level", "next_traded",
    "profit_guard_levels", "profit_guard_signal", "quantity", "stop_pct", "trail_pct", "volume_baseline",
]

# Breakeven stop sits slightly above entry to cover round-trip fee, slippage and sell tax (~0.33%).
BE_BUFFER_PCT = 0.35


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def stop_pct(atr_pct: float, p) -> float:
    return clamp(p.stop_atr_mult * atr_pct, p.stop_min, p.stop_max)


def trail_pct(atr_pct: float, p) -> float:
    return 0.0 if p.trail_atr_mult <= 0 else clamp(p.trail_atr_mult * atr_pct, p.trail_min, p.trail_max)


def exit_stop_level(entry: float, highest: float, stop_pct: float, trail_pct: float,
                    be_activate_pct: float = 0.0, step2_activate_pct: float = 0.0, step2_trail_pct: float = 0.0) -> tuple[float, str]:
    """Active stop price and exit reason ('stop' or 'trail') from entry price and highest price seen before the current bar."""
    level, reason = (entry * (1 - stop_pct / 100), "stop") if stop_pct > 0 else (0.0, "stop")
    if be_activate_pct > 0 and highest >= entry * (1 + be_activate_pct / 100):
        be_level = entry * (1 + BE_BUFFER_PCT / 100)
        if be_level > level:
            level, reason = be_level, "trail"
    if trail_pct > 0:
        tr_level = highest * (1 - trail_pct / 100)
        if tr_level > level:
            level, reason = tr_level, "trail"
    if step2_activate_pct > 0 and step2_trail_pct > 0 and highest >= entry * (1 + step2_activate_pct / 100):
        s2_level = highest * (1 - step2_trail_pct / 100)
        if s2_level > level:
            level, reason = s2_level, "trail"
    return level, reason


def profit_guard_levels(entry: float, highest: float, guard: dict) -> tuple[float | None, int | None, float, float | None]:
    """Current active stepped profit-guard floor from highest price seen before the bar.

    Returns (active_floor_krw, active_step_idx, active_sell_pct, next_trigger_krw):
      - active_step_idx >= 0: index into guard['steps']
      - active_step_idx == -1: top trailing tier (trail_activate_pct / trail_pct / trail_sell_pct)
      - None when no undone step has activated yet.
    """
    if entry <= 0 or not isinstance(guard, dict):
        return None, None, 0.0, None
    best_floor: float | None = None
    best_idx: int | None = None
    best_sell_pct = 0.0
    next_trigger: float | None = None
    for idx, step in enumerate(guard.get("steps") or []):
        if step.get("done"):
            continue
        trig = float(step.get("trigger_pct") or 0.0)
        flr = float(step.get("floor_pct") or 0.0)
        sell_pct = float(step.get("sell_pct") or 100.0)
        trig_px = entry * (1.0 + trig / 100.0)
        if highest >= trig_px:
            flr_px = entry * (1.0 + flr / 100.0)
            if best_floor is None or flr_px > best_floor:
                best_floor, best_idx, best_sell_pct = flr_px, idx, sell_pct
        elif next_trigger is None or trig_px < next_trigger:
            next_trigger = trig_px
    t_act = float(guard.get("trail_activate_pct") or 0.0)
    t_pct = float(guard.get("trail_pct") or 0.0)
    t_sell = float(guard.get("trail_sell_pct") or 100.0)
    if t_act > 0 and t_pct > 0 and not guard.get("trail_done"):
        t_trig_px = entry * (1.0 + t_act / 100.0)
        if highest >= t_trig_px:
            t_flr = highest * (1.0 - t_pct / 100.0)
            if best_floor is None or t_flr > best_floor:
                best_floor, best_idx, best_sell_pct = t_flr, -1, t_sell
        elif next_trigger is None or t_trig_px < next_trigger:
            next_trigger = t_trig_px
    return best_floor, best_idx, best_sell_pct, next_trigger


def profit_guard_signal(entry: float, highest: float, low: float, guard: dict, held_qty: int) -> tuple[float, int, int] | None:
    """When `low` touches the active profit-guard floor, returns (floor_krw, sell_qty, step_idx); else None."""
    if held_qty <= 0 or low <= 0:
        return None
    floor_krw, step_idx, sell_pct, _ = profit_guard_levels(entry, highest, guard)
    if floor_krw is None or step_idx is None or low > floor_krw:
        return None
    if sell_pct >= 100.0 or held_qty <= 1:
        sell_qty = held_qty
    else:
        sell_qty = min(held_qty, max(1, int(held_qty * sell_pct // 100)))
    return floor_krw, sell_qty, step_idx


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
