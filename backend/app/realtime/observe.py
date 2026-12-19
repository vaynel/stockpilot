"""Observe-only variant of the real-time ORB: the 15-minute gap hold from research D03.

A symbol the live ORB skips for its open gap is admitted here when the gap is inside the wider
observe range and the first `hold_minutes` minutes held the open:
  - every minute from 09:00 to 09:(hold_minutes - 1) has at least one trade,
  - the lowest trade in those minutes is at least open x (1 - hold_tol_pct / 100),
  - the last trade of minute hold_minutes - 1 is at or above the open.
The judgment is made when the opening range closes (or_minutes >= hold_minutes), so it only
uses ticks that already happened. Entry, chase, stop, 15:20 exit, quantity, position limit and
costs come unchanged from OrBreakoutEngine, the same code that simulates shadow fills.

Isolation from live trading: the event loop only puts ticks on a bounded queue and never waits.
A dedicated thread computes, a second one writes in order over its own one-connection engine with
statement and lock timeouts. A full queue, a failed restore or a failed write stops the observer
for the day; the live path never waits for it, including on reconnect and at startup.

The observer keeps its own virtual book, including the symbols the live ORB also trades, so its
position limit behaves like the variant account in the research. Only symbols outside the live
gap range are written, to `daytrade_observations`. Nothing here creates plans, intents or
daytrade_events, and a failure stops the observer without touching the stream.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import DaytradeObservation
from .engine import OrBreakoutEngine, SignalEvent, SymbolState
from .kis_ws import Tick

log = logging.getLogger(__name__)

ENV_SWITCH = "STOCKPILOT_OBSERVE_GAP_HOLD"
TICK_QUEUE = 20_000  # about a minute of ticks for 40 symbols
ROW_QUEUE = 2_000
BATCH = 200
STATEMENT_TIMEOUT_MS = 2_000
LOCK_TIMEOUT_MS = 500
PREVIOUS_WAIT_S = 5.0

# Failure reason per (config_id, trade day). Survives a new runtime, so a setup change after a
# failure does not restart a partial day. Plain dict writes only, safe from the event loop.
_failed_days: dict[tuple[int, date], str] = {}


def _log_off_loop(message: str, *args) -> None:
    """Logging may block on its handler, so the event loop hands it to a short-lived thread."""
    try:
        threading.Thread(target=log.error, args=(message, *args), name="gap-hold-log", daemon=True).start()
    except Exception:  # noqa: BLE001
        pass


def enabled() -> bool:
    """On unless STOCKPILOT_OBSERVE_GAP_HOLD is 0, false, off or no."""
    return os.environ.get(ENV_SWITCH, "1").strip().lower() not in ("0", "false", "off", "no")


@dataclass
class HoldTrack:
    minutes: set[int] = field(default_factory=set)
    low: float | None = None
    close: float | None = None


class GapHoldObserver(OrBreakoutEngine):
    """OrBreakoutEngine whose gap check admits held gaps. Emits events for gap-excluded symbols only."""

    def __init__(self, params, budget_krw, max_positions, baselines, *, hold_minutes: int = 15,
                 hold_tol_pct: float = 0.5, outer_min_pct: float = -5.0, outer_max_pct: float = 6.0, **kw):
        super().__init__(params, budget_krw, max_positions, baselines, **kw)
        if not 0 < hold_minutes <= self.or_minutes:
            raise ValueError("hold window must close before the opening range does")
        self.base_min_pct, self.base_max_pct = self.gap_min_pct, self.gap_max_pct
        # The inherited transition check now uses the wider range; held gaps are filtered below.
        self.gap_min_pct = min(outer_min_pct, self.base_min_pct)
        self.gap_max_pct = max(outer_max_pct, self.base_max_pct)
        self.hold_minutes = hold_minutes
        self.hold_tol_pct = hold_tol_pct
        self.variant = f"gap_hold_{hold_minutes}"
        self.tracks: dict[str, HoldTrack] = {s: HoldTrack() for s in self.states}
        self.restored: set[str] = set()  # positions rebuilt after a restart: no peak and quotes of the gap

    def excluded(self, st: SymbolState) -> bool:
        """True when the live ORB skips this symbol for its gap. Same rounded gap_pct and bounds."""
        return st.gap_pct is not None and not (self.base_min_pct <= st.gap_pct <= self.base_max_pct)

    def hold_failure(self, st: SymbolState) -> str:
        tr = self.tracks[st.symbol]
        if not st.day_open or any(m not in tr.minutes for m in range(self.hold_minutes)):
            return "gap_hold_missing_minute"
        if tr.low is None or tr.low < st.day_open * (1.0 - self.hold_tol_pct / 100.0):
            return "gap_hold_low_broken"
        if tr.close is None or tr.close < st.day_open:
            return "gap_hold_close_below_open"
        return ""

    def _skip(self, st: SymbolState, reason: str, price: float) -> SignalEvent:
        st.state, st.skip_reason = "skipped", reason
        return SignalEvent(kind="skip", symbol=st.symbol, name=st.name, reason=reason,
                           trigger_price=round(st.or_high or 0.0, 2), quoted_price=round(price, 2), qty=0,
                           stop_pct=self._stop_pct(st.symbol), trail_pct=self._trail_pct(st.symbol))

    def on_tick(self, tick: Tick, at_iso: str) -> list[SignalEvent]:
        st = self.states.get(tick.symbol)
        if st is None:
            return []
        slot = self._slot(tick.hhmmss)
        if 0 <= slot < self.hold_minutes and not tick.halted and tick.price > 0:
            tr = self.tracks[tick.symbol]
            tr.minutes.add(slot)
            tr.low = tick.price if tr.low is None else min(tr.low, tick.price)
            if slot == self.hold_minutes - 1:
                tr.close = tick.price
        # Same assignment the parent makes first, so the gap is known before the check below.
        if st.day_open is None and tick.open > 0:
            st.day_open = tick.open
            if st.prev_close > 0:
                st.gap_pct = round((tick.open / st.prev_close - 1.0) * 100.0, 2)
        if (st.state == "warming" and st.eligible and not tick.halted and slot >= self.or_minutes
                and st.or_high and st.or_low is not None and (st.or_high - st.or_low) / st.or_high >= 0.002
                and self.excluded(st)):
            if not (self.gap_min_pct <= st.gap_pct <= self.gap_max_pct):
                return [self._skip(st, "gap_outside_observe_range", tick.price)]
            reason = self.hold_failure(st)
            if reason:
                return [self._skip(st, reason, tick.price)]
        return [ev for ev in super().on_tick(tick, at_iso) if self.excluded(self.states[ev.symbol])]

    def force_eod_exits(self, at_iso: str) -> list[SignalEvent]:
        return [ev for ev in super().force_eod_exits(at_iso) if self.excluded(self.states[ev.symbol])]


def row_of(config_id: int, mode: str, spec, obs: GapHoldObserver, ev: SignalEvent, day: date, at: datetime) -> dict:
    """Same fill, slippage and P/L fields as a shadow DaytradeEvent.

    An exit of a position rebuilt after a restart has no reliable peak, trail or quotes for the gap,
    so it is flagged and its P/L is left empty and out of every total."""
    st, tr = obs.states[ev.symbol], obs.tracks[ev.symbol]
    fill = ev.kind in ("entry", "exit")
    restored = ev.kind == "exit" and ev.symbol in obs.restored
    slip = None
    if fill and ev.trigger_price > 0 and ev.quoted_price > 0:
        direction = 1 if ev.kind == "entry" else -1
        slip = round(direction * (ev.quoted_price - ev.trigger_price) / ev.trigger_price * 10000, 2)

    def dec(v):
        return None if v is None else Decimal(str(v))

    priced = ev.kind == "exit" and not restored
    return dict(
        config_id=config_id, assignment_id=spec.assignment_id, version_id=spec.version_id, trade_date=day,
        variant=obs.variant, mode=mode, symbol=ev.symbol, name=ev.name, event_type=ev.kind, reason=ev.reason,
        signal_at=at, gap_pct=dec(st.gap_pct), open_krw=dec(st.day_open), hold_low_krw=dec(tr.low),
        hold_close_krw=dec(tr.close), trigger_price_krw=dec(ev.trigger_price), quoted_price_krw=dec(ev.quoted_price),
        fill_price_krw=dec(ev.quoted_price) if fill else None, slippage_bps=dec(slip), qty=ev.qty,
        stop_pct=dec(ev.stop_pct), pnl_krw=dec(ev.pnl_krw) if priced else None,
        return_pct=dec(ev.return_pct) if priced else None, restored=restored,
    )


@lru_cache
def _db_engine():
    """Separate from the trading pool: one connection, short waits, never shared with orders."""
    return create_engine(
        settings().database_url, pool_size=1, max_overflow=0, pool_timeout=1, pool_pre_ping=True,
        connect_args={"options": f"-c statement_timeout={STATEMENT_TIMEOUT_MS} -c lock_timeout={LOCK_TIMEOUT_MS}"},
    )


def _session() -> Session:
    return Session(_db_engine(), expire_on_commit=False)


def restore(db, config_id: int, spec, obs: GapHoldObserver, day: date) -> None:
    """After a restart, finish open virtual positions and never enter a recorded symbol again.

    Independent of row order: any exit or skip ends the symbol, an entry alone reopens it."""
    rows = db.scalars(select(DaytradeObservation).where(
        DaytradeObservation.config_id == config_id, DaytradeObservation.trade_date == day,
        DaytradeObservation.variant == obs.variant, DaytradeObservation.assignment_id == spec.assignment_id,
        DaytradeObservation.version_id == spec.version_id, DaytradeObservation.symbol.in_(obs.states),
    )).all()
    by_symbol: dict[str, list[DaytradeObservation]] = {}
    for row in rows:
        by_symbol.setdefault(row.symbol, []).append(row)
    for symbol, found in by_symbol.items():
        st = obs.states[symbol]
        first = found[0]
        if first.gap_pct is not None:
            st.gap_pct = float(first.gap_pct)
        if first.open_krw is not None:
            st.day_open = float(first.open_krw)
        # No quote survives the restart: an end-of-day exit without a new tick falls back to the entry price.
        st.last_price = st.bid1 = st.ask1 = None
        if any(r.event_type in ("exit", "skip") for r in found):
            st.state, st.qty = "done", 0
            continue
        entry = next((r for r in found if r.event_type == "entry" and r.fill_price_krw and r.qty > 0), None)
        if not entry:
            st.state, st.qty = "skipped", 0
            continue
        price = float(entry.fill_price_krw)
        st.state, st.qty, st.entry_price, st.peak_price = "holding", entry.qty, price, price
        st.stop_price = round(price * (1.0 - float(entry.stop_pct or 0) / 100.0), 2)
        trail = obs._trail_pct(symbol)
        st.trail_price = round(price * (1.0 - trail / 100.0), 2) if trail > 0 else None
        obs.restored.add(symbol)


def build(engines) -> list[tuple]:
    """One observer per plain ORB assignment. Pure construction, no I/O. [] when switched off."""
    if not enabled():
        return []
    out = []
    for spec, eng in engines:
        if type(eng) is not OrBreakoutEngine:
            continue
        try:
            obs = GapHoldObserver(spec.params, spec.budget_krw, spec.max_positions, list(eng.baselines.values()),
                                  assignment_id=spec.assignment_id, strategy_name=spec.strategy_name,
                                  version_no=spec.version_no)
        except Exception as exc:  # noqa: BLE001
            _log_off_loop("gap hold observer not built: %s", type(exc).__name__)
            continue
        out.append((spec, obs))
    return out


class ObserverRuntime:
    """Runs the observers of one setup on two daemon threads. The event loop only calls offer()."""

    def __init__(self, config_id: int, mode: str, observers, day: date, previous: "ObserverRuntime | None" = None):
        self.config_id, self.mode, self.day = config_id, mode, day
        self.observers = list(observers)
        self.by_symbol: dict[str, list[tuple]] = {}
        for spec, obs in self.observers:
            for symbol in obs.states:
                self.by_symbol.setdefault(symbol, []).append((spec, obs))
        self.previous = previous
        self.ticks: queue.Queue = queue.Queue(maxsize=TICK_QUEUE)
        self.rows: queue.Queue = queue.Queue(maxsize=ROW_QUEUE)
        self.stopped = threading.Event()
        self.reason = ""
        self.written = 0
        self._last_eod = 0.0
        self._compute = threading.Thread(target=self._compute_loop, name="gap-hold-observer", daemon=True)
        self._writer = threading.Thread(target=self._write_loop, name="gap-hold-writer", daemon=True)

    def start(self) -> "ObserverRuntime":
        """Starts both threads. If either cannot start, the other is told to stop and this raises."""
        if not self.observers:
            self.stopped.set()
            return self
        try:
            self._compute.start()
            self._writer.start()
        except Exception:
            self.stop("thread_start_failed")
            raise
        return self

    # Event loop side: no I/O, not even logging. Failures only set a flag; the threads log them.
    def offer(self, tick: Tick, at: datetime) -> None:
        if self.stopped.is_set():
            return
        try:
            self.ticks.put_nowait((tick, at))
        except queue.Full:
            self.stop("tick_queue_full")

    def offer_eod(self, at: datetime) -> None:
        if self.stopped.is_set() or time.monotonic() - self._last_eod < 1.0:
            return
        self._last_eod = time.monotonic()
        self.offer(None, at)

    def stop(self, reason: str = "stopped") -> None:
        """Sets the flag and, for a failure, marks the day. Never logs: it runs on the event loop too."""
        if not self.stopped.is_set():
            self.reason = reason
            if reason != "stopped":
                _failed_days[(self.config_id, self.day)] = reason
            self.stopped.set()

    def join(self, timeout: float) -> bool:
        """True when both threads have ended. Only for observer threads and tests, never the live path."""
        end = time.monotonic() + timeout
        for thread in (self._compute, self._writer):
            if thread.is_alive():
                thread.join(max(0.0, end - time.monotonic()))
        return not (self._compute.is_alive() or self._writer.is_alive())

    def settle(self, timeout: float = 5.0) -> bool:
        """Test helper: wait until every offered tick is computed and every row written or dropped."""
        end = time.monotonic() + timeout
        while True:
            if self.ticks.unfinished_tasks == 0 and self.rows.unfinished_tasks == 0:
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.01)

    # Observer threads.
    def _compute_loop(self) -> None:
        try:
            self._compute_body()
        finally:
            if self.reason not in ("", "stopped"):
                log.error("gap hold observer stopped for the day: %s", self.reason)

    def _compute_body(self) -> None:
        # Drop the link at once: a chain of runtimes would otherwise keep every past day alive.
        previous, self.previous = self.previous, None
        try:
            if previous and not previous.join(PREVIOUS_WAIT_S):
                self.stop("previous_still_running")
            elif not self.stopped.is_set():
                with _session() as db:
                    for spec, obs in self.observers:
                        restore(db, self.config_id, spec, obs, self.day)
        except Exception as exc:  # noqa: BLE001
            self.stop(f"restore_failed:{type(exc).__name__}")
        finally:
            previous = None  # this frame lives all day; do not keep the old runtime through it
        while True:
            try:
                item = self.ticks.get(timeout=0.2)
            except queue.Empty:
                if self.stopped.is_set():
                    return
                continue
            try:
                if not self.stopped.is_set():
                    self._compute_one(*item)
            except Exception as exc:  # noqa: BLE001
                self.stop(f"compute_failed:{type(exc).__name__}")
            finally:
                self.ticks.task_done()

    def _compute_one(self, tick: Tick | None, at: datetime) -> None:
        clock = at.strftime("%H:%M:%S")
        if tick is None:
            pairs = [(spec, obs, obs.force_eod_exits(clock)) for spec, obs in self.observers]
        else:
            pairs = [(spec, obs, obs.on_tick(tick, clock)) for spec, obs in self.by_symbol.get(tick.symbol, ())]
        for spec, obs, events in pairs:
            for ev in events:
                try:
                    self.rows.put_nowait(row_of(self.config_id, self.mode, spec, obs, ev, self.day, at))
                except queue.Full:
                    self.stop("row_queue_full")
                    return

    def _write_loop(self) -> None:
        while True:
            try:
                batch = [self.rows.get(timeout=0.2)]
            except queue.Empty:
                if self.stopped.is_set() and not self._compute.is_alive():
                    return
                continue
            while len(batch) < BATCH:
                try:
                    batch.append(self.rows.get_nowait())
                except queue.Empty:
                    break
            try:
                if not self.stopped.is_set() or self.reason == "stopped":
                    # One writer and one transaction per batch keep rows in the order they happened.
                    with _session() as db:
                        db.add_all([DaytradeObservation(**row) for row in batch])
                        db.commit()
                    self.written += len(batch)
            except Exception as exc:  # noqa: BLE001
                self.stop(f"write_failed:{type(exc).__name__}")
            finally:
                for _ in batch:
                    self.rows.task_done()


def start(config_id: int, mode: str, engines, day: date, previous: ObserverRuntime | None = None) -> ObserverRuntime | None:
    """Builds and starts the observers without touching the database or logging on the caller's thread.

    Returns None when switched off, when nothing is observable, or when this day already failed."""
    if previous:
        previous.stop()
    for key in [k for k in _failed_days if k[1] != day]:
        _failed_days.pop(key, None)
    if (config_id, day) in _failed_days:
        return None
    runtime = None
    try:
        observers = build(engines)
        if not observers:
            return None
        runtime = ObserverRuntime(config_id, mode, observers, day, previous)
        return runtime.start()
    except Exception as exc:  # noqa: BLE001
        if runtime:
            runtime.stop("thread_start_failed")
        _log_off_loop("gap hold observer not started: %s", type(exc).__name__)
        return None
