"""Standalone asyncio daemon for multi-strategy real-time WebSocket daytrading.

Runs as `stockpilot-daytrader.service`:
    ./run.sh python -m app.realtime.runner

Reads the master switch (`daytrade_configs`) AND all enabled `ws_daytrade` rows in
`strategy_assignments` every 5 seconds. Each active daytrade assignment runs its own
in-memory strategy engine over the deduplicated KIS WebSocket tick stream (up to 40 symbols).
In `shadow` mode, fills are simulated at live ask1/bid1 and recorded with real measured
slippage (bp) and latency (ms). In `live` mode, orders go through `executor.py` guardrails.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta

import httpx
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import now
from ..backtest import service as bt_service
from ..brokers.base import KST
from ..config import settings
from ..db import session_factory
from ..market import bars
from ..models import (
    Account,
    DaytradeConfig,
    DaytradeSession,
    Stock,
    Strategy,
    StrategyAssignment,
    StrategyVersion,
    WatchItem,
)
from ..security import decrypt_json
from ..strategy import common as sb
from ..trading import planner, sizing
from . import observe
from .dispatch import Dispatcher, carried, reconciled, recover
from .engine import OrBreakoutEngine, SymbolBaseline, build_engine
from .kis_ws import MAX_SYMBOLS, KisWebSocketClient

log = logging.getLogger(__name__)
MARKET_START = dtime(8, 55)
MARKET_END = dtime(15, 30)
EOD_FORCE_TIME = dtime(15, 20)
FLUSH_INTERVAL = 2.0
POLL_INTERVAL = 5.0


@dataclass
class ActiveAssignmentSpec:
    assignment_id: int | None
    account_id: int
    version_id: int
    strategy_key: str
    strategy_name: str
    version_no: int
    params: dict
    budget_krw: float
    max_positions: int
    symbols: list[str]


def load_baselines(db: Session, symbols: list[str], params: dict, today: date) -> list[SymbolBaseline]:
    if not symbols:
        return []
    names = dict(db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_(symbols))).all())
    min_price = float(params.get("min_price_krw", 10000))
    min_tv = float(params.get("min_turnover_eok", 10.0))
    trend_ma = int(params.get("trend_ma_days", 0))
    atr_days = int(params.get("atr_days", 14))
    lookback = max(trend_ma, atr_days + 1, 20) * 2 + 20
    start = today - timedelta(days=lookback)
    end = today - timedelta(days=1)

    baselines: list[SymbolBaseline] = []
    with httpx.Client(base_url=settings().elasticsearch_url, timeout=60) as client:
        for sym in symbols[:MAX_SYMBOLS]:
            name = names.get(sym, sym)
            history = bars.load(sym, start, end, client)
            need = max(trend_ma, atr_days + 1, 20)
            if len(history) < need:
                baselines.append(SymbolBaseline(sym, name, 0.0, 2.0, 0.0, None, False, "history_short"))
                continue
            closes = np.array([float(d.close[d.traded()][-1]) for d in history[-need:] if d.traded().any()], dtype=float)
            if len(closes) < need or np.any(closes <= 0):
                baselines.append(SymbolBaseline(sym, name, 0.0, 2.0, 0.0, None, False, "history_invalid"))
                continue
            prev_close = float(closes[-1])
            atr = sb.atr_pct(history, atr_days) or 2.0
            vols = np.array([float(np.nansum(d.volume)) for d in history[-20:]], dtype=float)
            avg_tv = float(np.mean(closes[-20:] * vols)) / 1e8
            sma_val = float(np.mean(closes[-trend_ma:])) if trend_ma > 0 else None

            reason = ""
            if prev_close < min_price:
                reason = "price_below_min"
            elif min_tv > 0 and avg_tv < min_tv:
                reason = "turnover_low"
            elif sma_val is not None and prev_close < sma_val:
                reason = "below_trend_ma"
            baselines.append(SymbolBaseline(sym, name, prev_close, float(atr), avg_tv, sma_val, not bool(reason), reason))
    return baselines


def _ensure_session_row(db: Session, config_id: int) -> DaytradeSession:
    row = db.get(DaytradeSession, config_id)
    if not row:
        row = DaytradeSession(config_id=config_id, status="idle", active_mode="shadow", watchlist_state=[])
        db.add(row)
        db.flush()
    return row


def _save_session(
    config_id: int,
    *,
    status: str,
    ws_connected: bool,
    subscribed_count: int,
    tick_count: int,
    last_tick_at: datetime | None,
    active_mode: str,
    last_error: str | None,
    watchlist_state: list[dict],
) -> None:
    with session_factory()() as db:
        row = _ensure_session_row(db, config_id)
        row.status = status
        row.ws_connected = ws_connected
        row.subscribed_count = subscribed_count
        row.tick_count = tick_count
        row.last_tick_at = last_tick_at
        row.heartbeat_at = now()
        row.active_mode = active_mode
        row.last_error = last_error
        row.watchlist_state = watchlist_state
        db.commit()


def _load_active_setup() -> tuple[DaytradeConfig | None, Account | None, list[ActiveAssignmentSpec]]:
    """Loads the user's master daytrade config, connected KIS account, and all enabled ws_daytrade assignments."""
    with session_factory()() as db:
        cfg = db.scalar(select(DaytradeConfig).order_by(DaytradeConfig.config_id).limit(1))
        if not cfg:
            return None, None, []

        # Collect all enabled ws_daytrade assignments belonging to this owner.
        rows = db.execute(
            select(StrategyAssignment, StrategyVersion, Strategy, Account)
            .join(StrategyVersion, StrategyAssignment.version_id == StrategyVersion.version_id)
            .join(Strategy, StrategyVersion.strategy_id == Strategy.strategy_id)
            .join(Account, StrategyAssignment.account_id == Account.account_id)
            .where(Account.user_id == cfg.user_id, StrategyAssignment.enabled.is_(True))
            .order_by(StrategyAssignment.assignment_id)
        ).all()

        specs: list[ActiveAssignmentSpec] = []
        ws_account: Account | None = None
        has_ws_assignment = False
        for assign, ver, strat, acct in rows:
            mod = bt_service.STRATEGIES.get(strat.key)
            if not mod or getattr(mod, "EXECUTION_MODE", "") != "ws_daytrade":
                continue
            has_ws_assignment = True
            if ver.status != "passed" or strat.archived_at is not None:
                continue
            if not assign.watch_group_id:
                continue
            syms = list(db.scalars(select(WatchItem.symbol).where(WatchItem.group_id == assign.watch_group_id).order_by(WatchItem.symbol)))
            if not syms:
                continue
            if ws_account is None and acct.broker == "kis" and acct.connection_status == "connected" and acct.credential:
                _ = acct.credential
                ws_account = acct
            specs.append(
                ActiveAssignmentSpec(
                    assignment_id=assign.assignment_id,
                    account_id=assign.account_id,
                    version_id=ver.version_id,
                    strategy_key=strat.key,
                    strategy_name=strat.name,
                    version_no=ver.version_no,
                    params=dict(ver.params or {}),
                    budget_krw=float(sizing.budget(db, assign)),
                    max_positions=assign.max_positions,
                    symbols=syms[:MAX_SYMBOLS],
                )
            )

        # Fallback to single legacy DaytradeConfig fields only if no ws_daytrade assignment exists yet.
        if not has_ws_assignment and cfg.account_id and cfg.version_id and cfg.watch_group_id:
            ver = db.get(StrategyVersion, cfg.version_id)
            strat = db.get(Strategy, ver.strategy_id) if ver else None
            acct = db.get(Account, cfg.account_id)
            mod = bt_service.STRATEGIES.get(strat.key) if strat else None
            syms = list(db.scalars(select(WatchItem.symbol).where(WatchItem.group_id == cfg.watch_group_id).order_by(WatchItem.symbol)))
            if (
                ver
                and strat
                and acct
                and acct.user_id == cfg.user_id
                and strat.owner_user_id in (None, cfg.user_id)
                and mod
                and getattr(mod, "EXECUTION_MODE", "") == "ws_daytrade"
                and (cfg.mode != "live" or (ver.status == "passed" and strat.archived_at is None))
                and syms
            ):
                if acct.broker == "kis" and acct.connection_status == "connected" and acct.credential:
                    _ = acct.credential
                    ws_account = acct
                specs.append(
                    ActiveAssignmentSpec(
                        assignment_id=None,
                        account_id=acct.account_id,
                        version_id=ver.version_id,
                        strategy_key=strat.key,
                        strategy_name=strat.name,
                        version_no=ver.version_no,
                        params=dict(ver.params or {}),
                        budget_krw=float(cfg.budget_krw),
                        max_positions=cfg.max_positions,
                        symbols=syms[:MAX_SYMBOLS],
                    )
                )

        if ws_account is None:
            acct = db.scalar(
                select(Account)
                .where(Account.user_id == cfg.user_id, Account.broker == "kis", Account.connection_status == "connected")
                .order_by(Account.account_id)
                .limit(1)
            )
            if acct and acct.credential:
                _ = acct.credential
                ws_account = acct

        db.expunge_all()
        return cfg, ws_account, specs


def _combined_snapshot(pairs: list[tuple[ActiveAssignmentSpec, OrBreakoutEngine]]) -> list[dict]:
    out: list[dict] = []
    for _, eng in pairs:
        out.extend(eng.snapshot())
    return out


def _signature(cfg, specs, day):
    return (day, cfg.config_id, cfg.mode, cfg.enabled, cfg.updated_at,
            tuple((s.assignment_id, s.account_id, s.version_id, s.budget_krw, s.max_positions, tuple(s.symbols)) for s in specs))


async def _stream(client, cfg, engines, today, subscribed, sig, blocked=(), observers=None):
    dispatch = Dispatcher(blocked)
    stop = asyncio.Event()

    async def due(interval):
        try:
            await asyncio.wait_for(stop.wait(), interval)
            return False
        except asyncio.TimeoutError:
            return not stop.is_set()

    by_symbol = {}
    for spec, engine in engines:
        for symbol in engine.states:
            by_symbol.setdefault(symbol, []).append((spec, engine))
    tick_count = 0
    last_tick = None

    async def receive():
        nonlocal tick_count, last_tick
        async for tick in client.ticks():
            tick_count += 1
            last_tick = now()
            local = last_tick.astimezone(KST)
            if local.date() != today or local.time() >= MARKET_END:
                return
            at = local.strftime("%H:%M:%S")
            for spec, engine in by_symbol.get(tick.symbol, ()):
                for ev in engine.on_tick(tick, at):
                    dispatch.submit(cfg, spec, engine, ev, today, tick.recv_monotonic)
            if local.time() >= EOD_FORCE_TIME:
                for spec, engine in engines:
                    for ev in engine.force_eod_exits(at):
                        dispatch.submit(cfg, spec, engine, ev, today, tick.recv_monotonic)
            # Observe-only variants: a non-blocking hand-off after every live submit, computed on their own thread.
            if observers:
                observers.offer(tick, local)
                if local.time() >= EOD_FORCE_TIME:
                    observers.offer_eod(local)
            if tick_count % 32 == 0:
                await asyncio.sleep(0)

    async def monitor():
        while await due(POLL_INTERVAL):
            fresh, _, specs = await asyncio.to_thread(_load_active_setup)
            local = now().astimezone(KST)
            if not fresh or local.time() >= MARKET_END or _signature(fresh, specs, local.date()) != sig:
                return
            for account_id in list(dispatch.blocked):
                if await asyncio.to_thread(reconciled, account_id, today):
                    dispatch.blocked.discard(account_id)
            # Yesterday's overnight positions are sold by the watcher at the open. Their seats come free here.
            for spec, engine in engines:
                if engine.hold_days > 0:
                    try:
                        engine.carried_seats, engine.carried_symbols = await asyncio.to_thread(carried, spec, today)
                    except Exception as exc:  # noqa: BLE001  the last known seats stay until the next reading
                        log.warning("carried positions not read: %s", type(exc).__name__)

    async def snapshots():
        while await due(FLUSH_INTERVAL):
            local = now().astimezone(KST)
            if local.date() == today and EOD_FORCE_TIME <= local.time() < MARKET_END:
                received = time.monotonic()
                for spec, engine in engines:
                    for ev in engine.force_eod_exits(local.strftime("%H:%M:%S")):
                        dispatch.submit(cfg, spec, engine, ev, today, received)
                if observers:
                    observers.offer_eod(local)
            await asyncio.to_thread(_save_session, cfg.config_id, status="connected", ws_connected=True,
                                    subscribed_count=len(subscribed), tick_count=tick_count, last_tick_at=last_tick,
                                    active_mode=cfg.mode, last_error=None, watchlist_state=_combined_snapshot(engines))

    async def fills():
        while await due(FLUSH_INTERVAL):
            await dispatch.refresh(engines, today)

    tasks = [asyncio.create_task(fn()) for fn in (receive, monitor, snapshots)]
    if cfg.mode == "live":
        tasks.append(asyncio.create_task(fills()))
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        stop.set()
        tasks[0].cancel()
        await dispatch.close()
        await asyncio.gather(*tasks, return_exceptions=True)


async def run_forever() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log.info("stockpilot-daytrader starting (multi-strategy)")
    cached_sig: tuple | None = None
    engines: list[tuple[ActiveAssignmentSpec, OrBreakoutEngine]] = []
    observers: observe.ObserverRuntime | None = None
    backoff = 2.0

    while True:
        local = now().astimezone(KST)
        today = local.date()
        cfg, account, specs = _load_active_setup()
        if not cfg:
            await asyncio.sleep(POLL_INTERVAL)
            continue

        sig = _signature(cfg, specs, today)
        if sig != cached_sig:
            new_engines: list[tuple[ActiveAssignmentSpec, OrBreakoutEngine]] = []
            with session_factory()() as db:
                for sp in specs:
                    baselines = load_baselines(db, sp.symbols, sp.params, today)
                    eng = build_engine(
                        sp.strategy_key,
                        sp.params,
                        sp.budget_krw,
                        sp.max_positions,
                        baselines,
                        assignment_id=sp.assignment_id,
                        strategy_name=sp.strategy_name,
                        version_no=sp.version_no,
                        ws_engine=getattr(bt_service.STRATEGIES.get(sp.strategy_key), "WS_ENGINE", ""),
                    )
                    new_engines.append((sp, eng))
            engines = new_engines
            # Starts its own threads and restores from the database there; nothing here waits for it.
            observers = observe.start(cfg.config_id, cfg.mode, engines, today, observers)
            cached_sig = sig

        all_symbols = sorted({sym for sp, _ in engines for sym in sp.symbols})[:MAX_SYMBOLS]
        in_hours = MARKET_START <= local.time() < MARKET_END
        with session_factory()() as db:
            is_open = planner.market_open(db, today) if in_hours else False

        if not cfg.enabled or not engines or not in_hours or not is_open:
            _save_session(
                cfg.config_id,
                status="stopped" if not cfg.enabled else "idle",
                ws_connected=False,
                subscribed_count=len(all_symbols),
                tick_count=0,
                last_tick_at=None,
                active_mode=cfg.mode,
                last_error=None,
                watchlist_state=_combined_snapshot(engines),
            )
            await asyncio.sleep(POLL_INTERVAL)
            continue

        if not account or account.broker != "kis" or account.connection_status != "connected" or not account.credential:
            _save_session(
                cfg.config_id,
                status="error",
                ws_connected=False,
                subscribed_count=0,
                tick_count=0,
                last_tick_at=None,
                active_mode=cfg.mode,
                last_error="연결된 한국투자증권 계좌가 필요합니다.",
                watchlist_state=_combined_snapshot(engines),
            )
            await asyncio.sleep(POLL_INTERVAL)
            continue

        creds = decrypt_json(account.credential.secret_ciphertext)
        client = KisWebSocketClient(creds["app_key"], creds["app_secret"], account.environment)
        tick_count = 0
        last_tick_at: datetime | None = None

        try:
            _save_session(
                cfg.config_id,
                status="connecting",
                ws_connected=False,
                subscribed_count=0,
                tick_count=0,
                last_tick_at=None,
                active_mode=cfg.mode,
                last_error=None,
                watchlist_state=_combined_snapshot(engines),
            )
            blocked = await asyncio.to_thread(recover, engines, today) if cfg.mode == "live" else set()
            await client.connect()
            subscribed = await client.subscribe(all_symbols)
            backoff = 2.0
            _save_session(
                cfg.config_id,
                status="connected",
                ws_connected=True,
                subscribed_count=len(subscribed),
                tick_count=0,
                last_tick_at=None,
                active_mode=cfg.mode,
                last_error=None,
                watchlist_state=_combined_snapshot(engines),
            )

            await _stream(client, cfg, engines, today, subscribed, sig, blocked, observers)
        except Exception as exc:  # noqa: BLE001
            log.warning("KIS WebSocket loop interrupted: %s", type(exc).__name__)
            _save_session(
                cfg.config_id,
                status="reconnecting",
                ws_connected=False,
                subscribed_count=0,
                tick_count=tick_count,
                last_tick_at=last_tick_at,
                active_mode=cfg.mode,
                last_error=type(exc).__name__,
                watchlist_state=_combined_snapshot(engines),
            )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)
        finally:
            await client.close()


if __name__ == "__main__":
    asyncio.run(run_forever())
