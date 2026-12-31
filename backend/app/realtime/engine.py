"""In-memory sub-second Opening Range Breakout (ORB) daytrading engine.

Pure Python state machine with zero DB or network I/O on the tick hot path.
Mirrors `etf_ws_orb` strategy parameters exactly:
  - Opening Range [09:00 .. or_minutes)
  - Prior-day baseline checks (min_price_krw, min_turnover_eok, optional trend_ma_days)
  - Open gap bounds (gap_min_pct .. gap_max_pct)
  - Morning entry cutoff (entry_until, default 11:00)
  - Chase ceiling (chase_pct above OR high)
  - Tick-level fixed stop, trailing stop, and 15:20 forced EOD liquidation

A version with `hold_days` above 0 keeps its position overnight: this engine then sends no time exit at all, only
stops on the day of entry. The watcher sells it in the next session's opening call auction
(`auction.run_opening_exits`) and, if that does not fill, by its closing time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from ..market.bars import slot_of
from .kis_ws import Tick


@dataclass
class SymbolBaseline:
    symbol: str
    name: str
    prev_close: float
    atr_pct: float
    avg_turnover_eok: float
    sma_trend: float | None
    eligible: bool
    ineligible_reason: str = ""


@dataclass
class SymbolState:
    symbol: str
    name: str
    prev_close: float
    eligible: bool
    ineligible_reason: str = ""
    # warming | watching | holding | exiting | done | skipped | ineligible
    state: str = "warming"
    skip_reason: str = ""
    day_open: float | None = None
    gap_pct: float | None = None
    or_high: float | None = None
    or_low: float | None = None
    last_price: float | None = None
    ask1: float | None = None
    bid1: float | None = None
    halted: bool = False
    entry_price: float | None = None
    qty: int = 0
    stop_price: float | None = None
    trail_price: float | None = None
    peak_price: float | None = None
    plan_id: int | None = None
    confirmed_qty: int | None = None  # live broker fills, separate from signal size
    updated_at: str | None = None
    cum_pv: float = 0.0
    cum_vol: float = 0.0
    vwap: float | None = None
    pre_close: float | None = None
    pre_vwap: float | None = None
    minute_above_vwap: dict[int, bool] = field(default_factory=dict)


@dataclass(frozen=True)
class SignalEvent:
    kind: Literal["entry", "exit", "skip"]
    symbol: str
    name: str
    reason: str
    trigger_price: float
    quoted_price: float
    qty: int
    stop_pct: float
    trail_pct: float
    pnl_krw: float | None = None
    return_pct: float | None = None


class OrBreakoutEngine:
    """Evaluates ticks for up to 40 ETFs in memory for one daytrade assignment."""

    def __init__(
        self,
        params: dict,
        budget_krw: float,
        max_positions: int,
        baselines: list[SymbolBaseline],
        *,
        assignment_id: int | None = None,
        strategy_name: str = "비과세 ETF 실시간 ORB 단타",
        version_no: int = 1,
    ):
        self.assignment_id = assignment_id
        self.strategy_name = strategy_name
        self.version_no = version_no
        self.or_minutes = int(params.get("or_minutes", 30))
        self.line_label = f"OR {self.or_minutes}분 고점"
        self.gap_min_pct = float(params.get("gap_min_pct", -1.0))
        self.gap_max_pct = float(params.get("gap_max_pct", 2.0))
        self.chase_pct = float(params.get("chase_pct", 0.6))
        self.entry_until_slot = slot_of(str(params.get("entry_until", "11:00")))
        self.exit_slot = slot_of(str(params.get("exit_time", "15:20")))
        # 0 sells the same day. Above 0 the position is carried over: no time exit here, see the module docstring.
        self.hold_days = int(params.get("hold_days", 0) or 0)
        # Positions of this assignment bought on earlier days and still open (kept up to date by dispatch.carried).
        # They take seats, and their stocks may not be bought again while they are open. Always empty when hold_days is 0.
        self.carried_seats = 0
        self.carried_symbols: frozenset[str] = frozenset()
        self.stop_min = float(params.get("stop_min", 1.5))
        self.stop_max = float(params.get("stop_max", 1.5))
        self.stop_atr_mult = float(params.get("stop_atr_mult", 1.0))
        self.trail_min = float(params.get("trail_min", 0.0))
        self.trail_max = float(params.get("trail_max", 0.0))
        self.trail_atr_mult = float(params.get("trail_atr_mult", 0.0))
        self.risk_pct = float(params.get("risk_pct", 2.0))
        self.budget_krw = float(budget_krw)
        self.max_positions = int(max_positions)

        self.baselines: dict[str, SymbolBaseline] = {b.symbol: b for b in baselines}
        self.states: dict[str, SymbolState] = {}
        for b in baselines:
            self.states[b.symbol] = SymbolState(
                symbol=b.symbol,
                name=b.name,
                prev_close=b.prev_close,
                eligible=b.eligible,
                ineligible_reason=b.ineligible_reason,
                state="warming" if b.eligible else "ineligible",
                skip_reason=b.ineligible_reason,
                last_price=b.prev_close if b.prev_close > 0 else None,
            )

    def _slot(self, hhmmss: str) -> int:
        if len(hhmmss) < 4:
            return -1
        return slot_of(hhmmss[:4])

    def _stop_pct(self, symbol: str) -> float:
        atr = self.baselines[symbol].atr_pct
        return max(self.stop_min, min(self.stop_max, self.stop_atr_mult * atr))

    def _trail_pct(self, symbol: str) -> float:
        if self.trail_atr_mult <= 0:
            return 0.0
        atr = self.baselines[symbol].atr_pct
        return max(self.trail_min, min(self.trail_max, self.trail_atr_mult * atr))

    def _held_count(self) -> int:
        return sum(1 for st in self.states.values() if st.state in ("holding", "exiting")) + self.carried_seats

    def _calc_qty(self, price: float, stop_pct: float) -> int:
        if price <= 0 or stop_pct <= 0:
            return 0
        slot_cap = self.budget_krw / max(1, self.max_positions)
        risk_cap = (self.budget_krw * self.risk_pct / 100.0) / (price * stop_pct / 100.0)
        return max(0, int(min(slot_cap / price, risk_cap)))

    def _manage_holding(self, st: SymbolState, tick: Tick, slot: int) -> list[SignalEvent]:
        events: list[SignalEvent] = []
        if st.state != "holding" or not st.entry_price or st.qty <= 0:
            return events
        quote_out = tick.bid1 or tick.price
        eff_stop = st.stop_price or 0.0
        if st.trail_price and st.trail_price > eff_stop:
            eff_stop = st.trail_price

        exit_reason: str | None = None
        trigger_px = quote_out
        if eff_stop > 0 and tick.price <= eff_stop:
            exit_reason = "trail" if (st.trail_price and st.trail_price >= (st.stop_price or 0.0) and st.trail_price > st.entry_price * 0.9999) else "stop"
            trigger_px = eff_stop
        elif self.hold_days == 0 and slot >= self.exit_slot:
            exit_reason = "time_1520"
            trigger_px = tick.price

        if exit_reason:
            pnl = (quote_out * (1.0 - 0.00015) - st.entry_price * (1.0 + 0.00015)) * st.qty
            ret_pct = ((quote_out * (1.0 - 0.00015)) / (st.entry_price * (1.0 + 0.00015)) - 1.0) * 100.0
            events.append(
                SignalEvent(
                    kind="exit",
                    symbol=st.symbol,
                    name=st.name,
                    reason=exit_reason,
                    trigger_price=round(trigger_px, 2),
                    quoted_price=round(quote_out, 2),
                    qty=st.qty,
                    stop_pct=self._stop_pct(st.symbol),
                    trail_pct=self._trail_pct(st.symbol),
                    pnl_krw=round(pnl, 2),
                    return_pct=round(ret_pct, 3),
                )
            )
            st.state = "done"
            st.qty = 0
            return events

        # Update trailing peak after checking stop (no lookahead)
        if st.peak_price is None or tick.price > st.peak_price:
            st.peak_price = tick.price
            trl = self._trail_pct(st.symbol)
            if trl > 0:
                st.trail_price = round(st.peak_price * (1.0 - trl / 100.0), 2)
        return events

    def _try_enter(self, st: SymbolState, tick: Tick, trigger_line: float, entry_reason: str) -> list[SignalEvent]:
        events: list[SignalEvent] = []
        if st.symbol in self.carried_symbols:
            # Still held from an earlier day. It stays watched and may be bought once that position is sold.
            return events
        quote_in = tick.ask1 or tick.price
        max_chase = trigger_line * (1.0 + self.chase_pct / 100.0)
        stop_p = self._stop_pct(st.symbol)
        trail_p = self._trail_pct(st.symbol)
        if quote_in > max_chase:
            st.state, st.skip_reason = "skipped", "chase_exceeded"
            events.append(
                SignalEvent(
                    kind="skip",
                    symbol=st.symbol,
                    name=st.name,
                    reason="chase_exceeded",
                    trigger_price=round(trigger_line, 2),
                    quoted_price=round(quote_in, 2),
                    qty=0,
                    stop_pct=stop_p,
                    trail_pct=trail_p,
                )
            )
            return events
        if self._held_count() >= self.max_positions:
            if self._held_count() - self.carried_seats < self.max_positions:
                # Only yesterday's positions fill the seats. They are sold at the open, so it stays watched.
                return events
            st.state, st.skip_reason = "skipped", "max_positions"
            events.append(
                SignalEvent(
                    kind="skip",
                    symbol=st.symbol,
                    name=st.name,
                    reason="max_positions",
                    trigger_price=round(trigger_line, 2),
                    quoted_price=round(quote_in, 2),
                    qty=0,
                    stop_pct=stop_p,
                    trail_pct=trail_p,
                )
            )
            return events
        qty = self._calc_qty(quote_in, stop_p)
        if qty <= 0:
            st.state, st.skip_reason = "skipped", "size_zero"
            return events
        st.state = "holding"
        st.entry_price = quote_in
        st.qty = qty
        st.peak_price = quote_in
        st.stop_price = round(quote_in * (1.0 - stop_p / 100.0), 2)
        st.trail_price = round(quote_in * (1.0 - trail_p / 100.0), 2) if trail_p > 0 else None
        events.append(
            SignalEvent(
                kind="entry",
                symbol=st.symbol,
                name=st.name,
                reason=entry_reason,
                trigger_price=round(trigger_line, 2),
                quoted_price=round(quote_in, 2),
                qty=qty,
                stop_pct=stop_p,
                trail_pct=trail_p,
            )
        )
        return events

    def on_tick(self, tick: Tick, at_iso: str) -> list[SignalEvent]:
        st = self.states.get(tick.symbol)
        if st is None:
            return []

        st.last_price = tick.price
        st.ask1 = tick.ask1
        st.bid1 = tick.bid1
        st.halted = tick.halted
        st.updated_at = at_iso

        if st.day_open is None and tick.open > 0:
            st.day_open = tick.open
            if st.prev_close > 0:
                st.gap_pct = round((tick.open / st.prev_close - 1.0) * 100.0, 2)

        if tick.halted or (not st.eligible and st.state != "holding"):
            return []

        slot = self._slot(tick.hhmmss)
        if slot < 0:
            return []

        # 1. Holding management: fixed stop, trailing stop, or forced 15:20 EOD exit.
        if st.state == "holding" and st.entry_price and st.qty > 0:
            return self._manage_holding(st, tick, slot)

        # 2. Opening Range construction: 09:00 .. or_minutes - 1
        if slot < self.or_minutes:
            if st.state == "warming":
                hi = max(tick.price, tick.high) if tick.high > 0 else tick.price
                lo = min(tick.price, tick.low) if tick.low > 0 else tick.price
                st.or_high = hi if st.or_high is None else max(st.or_high, hi)
                st.or_low = lo if st.or_low is None else min(st.or_low, lo)
            return []

        # 3. Transition from warming to watching (validate gap & OR width once)
        if st.state == "warming":
            if st.or_high is None or st.or_low is None or st.or_high <= 0:
                st.state, st.skip_reason = "skipped", "no_or_data"
                return []
            if (st.or_high - st.or_low) / st.or_high < 0.002:
                st.state, st.skip_reason = "skipped", "narrow_or"
                return []
            if st.gap_pct is not None and not (self.gap_min_pct <= st.gap_pct <= self.gap_max_pct):
                st.state, st.skip_reason = "skipped", "gap_out_of_range"
                return []
            st.state = "watching"

        # 4. Breakout check while watching before entry_until
        if st.state == "watching":
            if slot >= self.entry_until_slot:
                st.state, st.skip_reason = "skipped", "entry_cutoff"
                return []
            if st.or_high and tick.price > st.or_high:
                return self._try_enter(st, tick, st.or_high, "or_breakout")
        return []

    def force_eod_exits(self, at_iso: str) -> list[SignalEvent]:
        """Liquidates any remaining open positions at 15:20 KST. An overnight version keeps them."""
        out: list[SignalEvent] = []
        if self.hold_days > 0:
            return out
        for st in self.states.values():
            if st.state != "holding" or not st.entry_price or st.qty <= 0:
                continue
            quote_out = st.bid1 or st.last_price or st.entry_price
            pnl = (quote_out * (1.0 - 0.00015) - st.entry_price * (1.0 + 0.00015)) * st.qty
            ret_pct = ((quote_out * (1.0 - 0.00015)) / (st.entry_price * (1.0 + 0.00015)) - 1.0) * 100.0
            out.append(
                SignalEvent(
                    kind="exit",
                    symbol=st.symbol,
                    name=st.name,
                    reason="time_1520",
                    trigger_price=round(quote_out, 2),
                    quoted_price=round(quote_out, 2),
                    qty=st.qty,
                    stop_pct=self._stop_pct(st.symbol),
                    trail_pct=self._trail_pct(st.symbol),
                    pnl_krw=round(pnl, 2),
                    return_pct=round(ret_pct, 3),
                )
            )
            st.state = "done"
            st.qty = 0
            st.updated_at = at_iso
        return out

    def snapshot(self) -> list[dict]:
        rows: list[dict] = []
        for st in self.states.values():
            gap_to_or = None
            if st.last_price and st.or_high and st.or_high > 0:
                gap_to_or = round((st.last_price / st.or_high - 1.0) * 100.0, 2)
            pnl_pct = None
            if st.state == "holding" and st.entry_price and st.last_price:
                pnl_pct = round((st.last_price / st.entry_price - 1.0) * 100.0, 2)
            rows.append(
                {
                    "assignment_id": str(self.assignment_id) if self.assignment_id is not None else None,
                    "strategy_name": self.strategy_name,
                    "version_no": self.version_no,
                    "symbol": st.symbol,
                    "name": st.name,
                    "prev_close_krw": round(st.prev_close) if st.prev_close else None,
                    "price_krw": round(st.last_price) if st.last_price else None,
                    "ask1_krw": round(st.ask1) if st.ask1 else None,
                    "bid1_krw": round(st.bid1) if st.bid1 else None,
                    "line_label": self.line_label,
                    "line_krw": round(st.or_high) if st.or_high else None,
                    "or_high_krw": round(st.or_high) if st.or_high else None,
                    "or_low_krw": round(st.or_low) if st.or_low else None,
                    "gap_pct": st.gap_pct,
                    "distance_pct": gap_to_or,
                    "state": st.state,
                    "actionable": st.state in ("holding", "watching", "warming"),
                    "skip_reason": st.skip_reason or None,
                    "entry_price_krw": round(st.entry_price) if st.entry_price else None,
                    "qty": st.qty if st.confirmed_qty is None else st.confirmed_qty,
                    "stop_krw": round(st.stop_price) if st.stop_price else None,
                    "trail_krw": round(st.trail_price) if st.trail_price else None,
                    "pnl_pct": pnl_pct,
                    "updated_at": st.updated_at,
                }
            )
        return rows


class VwapMomentumEngine(OrBreakoutEngine):
    """Real-time WebSocket VWAP Intraday Momentum engine mirroring `etf_ws_vwap_mom`."""

    def __init__(
        self,
        params: dict,
        budget_krw: float,
        max_positions: int,
        baselines: list[SymbolBaseline],
        *,
        assignment_id: int | None = None,
        strategy_name: str = "비과세 ETF 실시간 VWAP 추세 단타",
        version_no: int = 1,
    ):
        super().__init__(
            params,
            budget_krw,
            max_positions,
            baselines,
            assignment_id=assignment_id,
            strategy_name=strategy_name,
            version_no=version_no,
        )
        self.entry_from_str = str(params.get("entry_from", "12:30"))
        self.entry_from_slot = slot_of(self.entry_from_str)
        self.entry_until_slot = slot_of(str(params.get("entry_until", "14:30")))
        self.min_morning_ret_pct = float(params.get("min_morning_ret_pct", 0.3))
        self.vwap_hold_pct = float(params.get("vwap_hold_pct", 65.0))
        self.gap_min_pct = float(params.get("gap_min_pct", -1.5))
        self.gap_max_pct = float(params.get("gap_max_pct", 2.0))
        self.line_label = f"VWAP 강세 고점 ({self.entry_from_str})"

    def _update_vwap(self, st: SymbolState, tick: Tick) -> None:
        if tick.acc_amount > 0 and tick.acc_volume > 0:
            st.vwap = tick.acc_amount / tick.acc_volume
        else:
            vol = tick.exec_volume if tick.exec_volume > 0 else 1.0
            st.cum_pv += tick.price * vol
            st.cum_vol += vol
            st.vwap = st.cum_pv / st.cum_vol if st.cum_vol > 0 else tick.price

    def on_tick(self, tick: Tick, at_iso: str) -> list[SignalEvent]:
        st = self.states.get(tick.symbol)
        if st is None:
            return []

        st.last_price = tick.price
        st.ask1 = tick.ask1
        st.bid1 = tick.bid1
        st.halted = tick.halted
        st.updated_at = at_iso
        self._update_vwap(st, tick)

        if st.day_open is None and tick.open > 0:
            st.day_open = tick.open
            if st.prev_close > 0:
                st.gap_pct = round((tick.open / st.prev_close - 1.0) * 100.0, 2)

        if tick.halted or (not st.eligible and st.state != "holding"):
            return []

        slot = self._slot(tick.hhmmss)
        if slot < 0:
            return []

        # 1. Holding management: fixed stop, trailing stop, or forced 15:20 EOD exit.
        if st.state == "holding" and st.entry_price and st.qty > 0:
            return self._manage_holding(st, tick, slot)

        # 2. Morning VWAP & range observation: 09:00 .. entry_from - 1
        if slot < self.entry_from_slot:
            if st.state == "warming":
                hi = max(tick.price, tick.high) if tick.high > 0 else tick.price
                lo = min(tick.price, tick.low) if tick.low > 0 else tick.price
                st.or_high = hi if st.or_high is None else max(st.or_high, hi)
                st.or_low = lo if st.or_low is None else min(st.or_low, lo)
                st.pre_close = tick.price
                st.pre_vwap = st.vwap
                if slot >= 5 and st.vwap and st.vwap > 0:
                    st.minute_above_vwap[slot] = tick.price >= st.vwap
            return []

        # 3. Transition from warming to watching at entry_from (validate once)
        if st.state == "warming":
            if st.or_high is None or st.or_low is None or st.or_high <= 0 or not st.day_open or st.pre_close is None:
                st.state, st.skip_reason = "skipped", "no_or_data"
                return []
            if (st.or_high - st.or_low) / st.or_high < 0.004:
                st.state, st.skip_reason = "skipped", "narrow_range"
                return []
            if st.gap_pct is not None and not (self.gap_min_pct <= st.gap_pct <= self.gap_max_pct):
                st.state, st.skip_reason = "skipped", "gap_out_of_range"
                return []
            morning_ret = (st.pre_close / st.day_open - 1.0) * 100.0
            if morning_ret < self.min_morning_ret_pct:
                st.state, st.skip_reason = "skipped", "weak_morning"
                return []
            if st.pre_vwap and st.pre_vwap > 0 and st.pre_close < st.pre_vwap:
                st.state, st.skip_reason = "skipped", "below_vwap"
                return []
            if self.vwap_hold_pct > 0:
                if not st.minute_above_vwap:
                    st.state, st.skip_reason = "skipped", "vwap_hold_low"
                    return []
                hold_ratio = sum(1 for ok in st.minute_above_vwap.values() if ok) / len(st.minute_above_vwap) * 100.0
                if hold_ratio < self.vwap_hold_pct:
                    st.state, st.skip_reason = "skipped", "vwap_hold_low"
                    return []
            st.state = "watching"

        # 4. Breakout check while watching before entry_until
        if st.state == "watching":
            if slot >= self.entry_until_slot:
                st.state, st.skip_reason = "skipped", "entry_cutoff"
                return []
            if st.or_high and tick.price > st.or_high:
                if st.vwap and st.vwap > 0 and st.or_high < st.vwap:
                    return []
                return self._try_enter(st, tick, st.or_high, "vwap_mom_breakout")
        return []


def build_engine(
    strategy_key: str,
    params: dict,
    budget_krw: float,
    max_positions: int,
    baselines: list[SymbolBaseline],
    *,
    assignment_id: int | None = None,
    strategy_name: str = "",
    version_no: int = 1,
    ws_engine: str = "",
) -> OrBreakoutEngine:
    """Instantiates the matching in-memory WebSocket engine for a ws_daytrade strategy key.

    `ws_engine` is the strategy module's WS_ENGINE. A module that reuses another one's entry rules under a new key
    names the engine there ("vwap_mom"); without it the key decides.
    """
    if ws_engine == "vwap_mom" or (not ws_engine and strategy_key == "etf_ws_vwap_mom"):
        return VwapMomentumEngine(
            params,
            budget_krw,
            max_positions,
            baselines,
            assignment_id=assignment_id,
            strategy_name=strategy_name or "비과세 ETF 실시간 VWAP 추세 단타",
            version_no=version_no,
        )
    return OrBreakoutEngine(
        params,
        budget_krw,
        max_positions,
        baselines,
        assignment_id=assignment_id,
        strategy_name=strategy_name or "비과세 ETF 실시간 ORB 단타",
        version_no=version_no,
    )
