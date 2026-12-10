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
    StrategyAssignment,
    StrategyVersion,
    TradePlan,
    WatchItem,
)
from ..security import decrypt_json
from ..strategy import common as sb
from ..trading import executor, planner, reasons, sizing
from ..trading.ticks import floor_price
from .engine import OrBreakoutEngine, SignalEvent, SymbolBaseline, build_engine
from .kis_ws import MAX_SYMBOLS, KisWebSocketClient

log = logging.getLogger(__name__)
MARKET_START = dtime(8, 55)
MARKET_END = dtime(15, 35)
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


def _record_and_dispatch(
    config: DaytradeConfig,
    spec: ActiveAssignmentSpec,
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
    event_kind = ev.kind
    event_reason = ev.reason
    event_qty = ev.qty
    with session_factory()() as db:
        if mode == "live" and ev.kind in ("entry", "exit"):
            st = engine.states.get(ev.symbol)
            if ev.kind == "entry":
                ver = db.get(StrategyVersion, spec.version_id)
                strat = db.get(Strategy, ver.strategy_id) if ver else None
                if not ver or ver.status != "passed" or not strat or strat.archived_at is not None:
                    if st:
                        st.state = "skipped"
                        st.skip_reason = "version_not_passed"
                        st.qty = 0
                        st.entry_price = None
                        st.stop_price = None
                        st.trail_price = None
                        st.plan_id = None
                    event_kind = "skip"
                    event_reason = "version_not_passed"
                    event_qty = 0
                    fill_px = None
                else:
                    plan = TradePlan(
                        account_id=spec.account_id,
                        assignment_id=spec.assignment_id,
                        version_id=spec.version_id,
                        trade_date=trade_date,
                        symbol=ev.symbol,
                        name=ev.name,
                        budget_krw=Decimal(str(round(spec.budget_krw / max(1, spec.max_positions)))),
                        stop_pct=Decimal(str(round(ev.stop_pct, 3))),
                        trail_pct=Decimal(str(round(ev.trail_pct, 3))),
                        exit_time=str(spec.params.get("exit_time", "15:20")),
                        hold_days=0,
                        line_price_krw=Decimal(str(ev.trigger_price)),
                        chase_limit_krw=Decimal(str(floor_price(ev.trigger_price * (1.0 + engine.chase_pct / 100.0)))),
                    )
                    db.add(plan)
                    db.flush()
                    if st:
                        st.plan_id = plan.plan_id
                    limit_px = floor_price(min(ev.trigger_price * (1.0 + engine.chase_pct / 100.0), ev.quoted_price * 1.003))
                    intent = executor.new_intent(db, plan, "entry", ev.qty, limit_px, expected_price=ev.quoted_price,
                                                 why=reasons.for_entry(db, plan, ev.reason, line=ev.trigger_price))
                    db.commit()
                    if intent:
                        executor.send(db, intent.intent_id)
                        db.expire_all()
                        checked = db.get(type(intent), intent.intent_id)
                        if checked and checked.status not in ("accepted", "done", "sending", "unknown"):
                            # Order was held or rejected by executor.gate/broker: free the in-memory slot cleanly.
                            if st:
                                st.state = "skipped"
                                st.skip_reason = checked.hold_reason or checked.status
                                st.qty = 0
                                st.entry_price = None
                                st.stop_price = None
                                st.trail_price = None
                                st.plan_id = None
                            event_kind = "skip"
                            event_reason = checked.hold_reason or checked.status
                            event_qty = 0
                            fill_px = None
                    else:
                        if st:
                            st.state = "skipped"
                            st.skip_reason = "duplicate_plan"
                            st.qty = 0
                            st.entry_price = None
                            st.plan_id = None
                        event_kind = "skip"
                        event_reason = "duplicate_plan"
                        event_qty = 0
                        fill_px = None
            elif ev.kind == "exit" and st and st.plan_id:
                plan = db.get(TradePlan, st.plan_id)
                if plan and (plan.state == "entering" or plan.held_qty == 0):
                    acct = db.get(Account, spec.account_id)
                    if acct:
                        executor.settle(db, acct, sending=False)
                        db.refresh(plan)
                if plan and plan.state == "holding" and plan.held_qty > 0:
                    sell_px = floor_price(ev.quoted_price * 0.995)
                    intent = executor.new_intent(db, plan, "exit", plan.held_qty, sell_px, reason=ev.reason, expected_price=ev.quoted_price,
                                                 why=reasons.for_exit(db, plan, ev.reason, level=ev.trigger_price))
                    db.commit()
                    if intent:
                        executor.send(db, intent.intent_id)
                        event_qty = plan.held_qty

        db.add(
            DaytradeEvent(
                config_id=config.config_id,
                trade_date=trade_date,
                symbol=ev.symbol,
                name=ev.name,
                mode=mode,
                event_type=event_kind,
                reason=event_reason,
                trigger_price_krw=Decimal(str(ev.trigger_price)),
                quoted_price_krw=Decimal(str(ev.quoted_price)),
                fill_price_krw=Decimal(str(fill_px)) if fill_px is not None else None,
                slippage_bps=Decimal(str(slip_bps)) if slip_bps is not None else None,
                qty=event_qty,
                pnl_krw=Decimal(str(ev.pnl_krw)) if ev.pnl_krw is not None and event_kind == "exit" else None,
                return_pct=Decimal(str(ev.return_pct)) if ev.return_pct is not None and event_kind == "exit" else None,
                latency_ms=latency_ms,
            )
        )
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


async def run_forever() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log.info("stockpilot-daytrader starting (multi-strategy)")
    cached_sig: tuple | None = None
    engines: list[tuple[ActiveAssignmentSpec, OrBreakoutEngine]] = []
    backoff = 2.0

    while True:
        local = now().astimezone(KST)
        today = local.date()
        cfg, account, specs = _load_active_setup()
        if not cfg:
            await asyncio.sleep(POLL_INTERVAL)
            continue

        sig = (
            today,
            tuple(
                (s.assignment_id, s.version_id, s.budget_krw, s.max_positions, tuple(s.symbols))
                for s in specs
            ),
        )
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
                    )
                    new_engines.append((sp, eng))
            engines = new_engines
            cached_sig = sig

        all_symbols = sorted({sym for sp, _ in engines for sym in sp.symbols})[:MAX_SYMBOLS]
        in_hours = MARKET_START <= local.time() <= MARKET_END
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
                watchlist_state=_combined_snapshot(engines),
            )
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

            async for tick in client.ticks():
                tick_count += 1
                ts_now = now()
                last_tick_at = ts_now
                local_now = ts_now.astimezone(KST)
                at_text = local_now.strftime("%H:%M:%S")
                for sp, eng in engines:
                    if tick.symbol not in eng.states:
                        continue
                    for ev in eng.on_tick(tick, at_text):
                        lat_ms = int((time.monotonic() - tick.recv_monotonic) * 1000)
                        _record_and_dispatch(cfg, sp, eng, ev, today, lat_ms)

                if local_now.time() >= EOD_FORCE_TIME:
                    for sp, eng in engines:
                        for ev in eng.force_eod_exits(at_text):
                            _record_and_dispatch(cfg, sp, eng, ev, today, 0)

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
                        watchlist_state=_combined_snapshot(engines),
                    )
                    last_flush = mono

                if mono - last_cfg_check >= POLL_INTERVAL:
                    last_cfg_check = mono
                    fresh_cfg, _, fresh_specs = _load_active_setup()
                    fresh_sig = (
                        today,
                        tuple(
                            (s.assignment_id, s.version_id, s.budget_krw, s.max_positions, tuple(s.symbols))
                            for s in fresh_specs
                        ),
                    )
                    if not fresh_cfg or not fresh_cfg.enabled or local_now.time() > MARKET_END or fresh_sig != cached_sig:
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
                watchlist_state=_combined_snapshot(engines),
            )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)
        finally:
            await client.close()


if __name__ == "__main__":
    asyncio.run(run_forever())
