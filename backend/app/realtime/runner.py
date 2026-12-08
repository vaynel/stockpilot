"""Standalone asyncio daemon for real-time WebSocket ETF ORB daytrading.

Runs as `stockpilot-daytrader.service`:
    ./run.sh python -m app.realtime.runner

Reads `daytrade_configs` every 5 seconds. Outside market hours (08:55..15:35 KST) it refreshes
baseline watchlist previews and stays `idle`. During market hours when `enabled = True`, it
connects to KIS WebSocket (`H0STCNT0`), evaluates every tick in `OrBreakoutEngine`, writes
heartbeats and per-symbol states into `daytrade_sessions`, logs signals and measured slippage
into `daytrade_events`, and in `live` mode routes orders through `executor.py`.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime, time as dtime, timedelta
from decimal import Decimal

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
    DaytradeEvent,
    DaytradeSession,
    Stock,
    Strategy,
    StrategyVersion,
    TradePlan,
    WatchGroup,
    WatchItem,
)
from ..security import decrypt_json
from ..strategy import common as sb
from ..trading import executor, planner
from ..trading.ticks import floor_price
from .engine import OrBreakoutEngine, SignalEvent, SymbolBaseline
from .kis_ws import MAX_SYMBOLS, KisWebSocketClient

log = logging.getLogger(__name__)
MARKET_START = dtime(8, 55)
MARKET_END = dtime(15, 35)
EOD_FORCE_TIME = dtime(15, 20)
FLUSH_INTERVAL = 2.0
POLL_INTERVAL = 5.0


def load_baselines(db: Session, symbols: list[str], params: dict, today: date) -> list[SymbolBaseline]:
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


def _record_and_dispatch(
    config: DaytradeConfig,
    engine: OrBreakoutEngine,
    ev: SignalEvent,
    trade_date: date,
    latency_ms: int,
) -> None:
    mode = config.mode
    slip_bps = None
    if ev.trigger_price > 0 and ev.quoted_price > 0:
        direction = 1.0 if ev.kind == "entry" else -1.0
        slip_bps = round(direction * (ev.quoted_price - ev.trigger_price) / ev.trigger_price * 10000.0, 2)

    fill_px = ev.quoted_price if ev.kind in ("entry", "exit") else None
    with session_factory()() as db:
        if mode == "live" and ev.kind in ("entry", "exit") and config.account_id and config.version_id:
            st = engine.states.get(ev.symbol)
            if ev.kind == "entry":
                plan = TradePlan(
                    account_id=config.account_id,
                    version_id=config.version_id,
                    trade_date=trade_date,
                    symbol=ev.symbol,
                    name=ev.name,
                    budget_krw=Decimal(str(round(float(config.budget_krw) / max(1, config.max_positions)))),
                    stop_pct=Decimal(str(round(ev.stop_pct, 3))),
                    trail_pct=Decimal(str(round(ev.trail_pct, 3))),
                    exit_time="15:20",
                    hold_days=0,
                    line_price_krw=Decimal(str(ev.trigger_price)),
                    chase_limit_krw=Decimal(str(floor_price(ev.trigger_price * (1.0 + engine.chase_pct / 100.0)))),
                )
                db.add(plan)
                db.flush()
                if st:
                    st.plan_id = plan.plan_id
                limit_px = floor_price(min(ev.trigger_price * (1.0 + engine.chase_pct / 100.0), ev.quoted_price * 1.003))
                intent = executor.new_intent(db, plan, "entry", ev.qty, limit_px, expected_price=ev.quoted_price)
                db.commit()
                if intent:
                    executor.send(db, intent.intent_id)
            elif ev.kind == "exit" and st and st.plan_id:
                plan = db.get(TradePlan, st.plan_id)
                if plan and plan.state == "holding" and plan.held_qty > 0:
                    sell_px = floor_price(ev.quoted_price * 0.995)
                    intent = executor.new_intent(db, plan, "exit", plan.held_qty, sell_px, reason=ev.reason, expected_price=ev.quoted_price)
                    db.commit()
                    if intent:
                        executor.send(db, intent.intent_id)

        db.add(
            DaytradeEvent(
                config_id=config.config_id,
                trade_date=trade_date,
                symbol=ev.symbol,
                name=ev.name,
                mode=mode,
                event_type=ev.kind,
                reason=ev.reason,
                trigger_price_krw=Decimal(str(ev.trigger_price)),
                quoted_price_krw=Decimal(str(ev.quoted_price)),
                fill_price_krw=Decimal(str(fill_px)) if fill_px is not None else None,
                slippage_bps=Decimal(str(slip_bps)) if slip_bps is not None else None,
                qty=ev.qty,
                pnl_krw=Decimal(str(ev.pnl_krw)) if ev.pnl_krw is not None else None,
                return_pct=Decimal(str(ev.return_pct)) if ev.return_pct is not None else None,
                latency_ms=latency_ms,
            )
        )
        db.commit()


def _load_active_setup() -> tuple[DaytradeConfig | None, Account | None, dict | None, list[str]]:
    with session_factory()() as db:
        cfg = db.scalar(select(DaytradeConfig).order_by(DaytradeConfig.config_id).limit(1))
        if not cfg:
            return None, None, None, []
        account = db.get(Account, cfg.account_id) if cfg.account_id else None
        if account:
            _ = account.credential
        version = db.get(StrategyVersion, cfg.version_id) if cfg.version_id else None
        symbols: list[str] = []
        if cfg.watch_group_id:
            symbols = list(db.scalars(select(WatchItem.symbol).where(WatchItem.group_id == cfg.watch_group_id).order_by(WatchItem.symbol)))
        db.expunge_all()
        return cfg, account, (dict(version.params) if version else None), symbols[:MAX_SYMBOLS]


async def run_forever() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log.info("stockpilot-daytrader starting")
    cached_sig: tuple | None = None
    engine: OrBreakoutEngine | None = None
    backoff = 2.0

    while True:
        local = now().astimezone(KST)
        today = local.date()
        cfg, account, params, symbols = _load_active_setup()
        if not cfg:
            await asyncio.sleep(POLL_INTERVAL)
            continue

        sig = (today, cfg.version_id, cfg.watch_group_id, float(cfg.budget_krw), cfg.max_positions, tuple(symbols))
        if params and symbols and sig != cached_sig:
            with session_factory()() as db:
                baselines = load_baselines(db, symbols, params, today)
            engine = OrBreakoutEngine(params, float(cfg.budget_krw), cfg.max_positions, baselines)
            cached_sig = sig

        in_hours = MARKET_START <= local.time() <= MARKET_END
        with session_factory()() as db:
            is_open = planner.market_open(db, today) if in_hours else False

        if not cfg.enabled or not in_hours or not is_open:
            _save_session(
                cfg.config_id,
                status="stopped" if not cfg.enabled else "idle",
                ws_connected=False,
                subscribed_count=len(symbols) if engine else 0,
                tick_count=0,
                last_tick_at=None,
                active_mode=cfg.mode,
                last_error=None,
                watchlist_state=engine.snapshot() if engine else [],
            )
            await asyncio.sleep(POLL_INTERVAL)
            continue

        if not account or account.broker != "kis" or account.connection_status != "connected" or not account.credential or not engine:
            _save_session(
                cfg.config_id,
                status="error",
                ws_connected=False,
                subscribed_count=0,
                tick_count=0,
                last_tick_at=None,
                active_mode=cfg.mode,
                last_error="연결된 한국투자증권 계좌 또는 전략 설정을 확인하세요.",
                watchlist_state=engine.snapshot() if engine else [],
            )
            await asyncio.sleep(POLL_INTERVAL)
            continue

        creds = decrypt_json(account.credential.secret_ciphertext)
        client = KisWebSocketClient(creds["app_key"], creds["app_secret"], account.environment)
        tick_count = 0
        last_tick_at: datetime | None = None
        last_flush = time.monotonic()
        last_cfg_check = time.monotonic()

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
                watchlist_state=engine.snapshot(),
            )
            await client.connect()
            subscribed = await client.subscribe(symbols)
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
                watchlist_state=engine.snapshot(),
            )

            async for tick in client.ticks():
                tick_count += 1
                ts_now = now()
                last_tick_at = ts_now
                local_now = ts_now.astimezone(KST)
                events = engine.on_tick(tick, local_now.strftime("%H:%M:%S"))
                for ev in events:
                    lat_ms = int((time.monotonic() - tick.recv_monotonic) * 1000)
                    _record_and_dispatch(cfg, engine, ev, today, lat_ms)

                if local_now.time() >= EOD_FORCE_TIME:
                    for ev in engine.force_eod_exits(local_now.strftime("%H:%M:%S")):
                        _record_and_dispatch(cfg, engine, ev, today, 0)

                mono = time.monotonic()
                if mono - last_flush >= FLUSH_INTERVAL:
                    _save_session(
                        cfg.config_id,
                        status="connected",
                        ws_connected=True,
                        subscribed_count=len(subscribed),
                        tick_count=tick_count,
                        last_tick_at=last_tick_at,
                        active_mode=cfg.mode,
                        last_error=None,
                        watchlist_state=engine.snapshot(),
                    )
                    last_flush = mono

                if mono - last_cfg_check >= POLL_INTERVAL:
                    last_cfg_check = mono
                    fresh_cfg, _, _, fresh_syms = _load_active_setup()
                    if (
                        not fresh_cfg
                        or not fresh_cfg.enabled
                        or local_now.time() > MARKET_END
                        or (today, fresh_cfg.version_id, fresh_cfg.watch_group_id, float(fresh_cfg.budget_krw), fresh_cfg.max_positions, tuple(fresh_syms)) != cached_sig
                    ):
                        break
                    cfg = fresh_cfg

        except Exception as exc:  # noqa: BLE001
            log.warning("KIS WebSocket loop interrupted: %s", exc)
            _save_session(
                cfg.config_id,
                status="reconnecting",
                ws_connected=False,
                subscribed_count=0,
                tick_count=tick_count,
                last_tick_at=last_tick_at,
                active_mode=cfg.mode,
                last_error=f"{type(exc).__name__}: {exc}"[:240],
                watchlist_state=engine.snapshot(),
            )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)
        finally:
            await client.close()


if __name__ == "__main__":
    asyncio.run(run_forever())
