"""Real-time WebSocket daytrading status, configuration, and shadow/live event logs."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select, true
from sqlalchemy.orm import Session, aliased

from .. import audit
from ..auth import current_user, now
from ..backtest import service as bt_service
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..models import (
    Account,
    BacktestRun,
    DaytradeConfig,
    DaytradeEvent,
    DaytradeSession,
    Strategy,
    StrategyAssignment,
    StrategyVersion,
    User,
    WatchGroup,
    WatchItem,
)
from ..trading import sizing

router = APIRouter()


class DaytradeConfigView(BaseModel):
    config_id: str
    enabled: bool
    mode: Literal["shadow", "live"]
    account_id: str | None
    version_id: str | None
    watch_group_id: str | None
    budget_krw: str
    max_positions: int
    updated_at: datetime


class DaytradeWatchRow(BaseModel):
    assignment_id: str | None = None
    strategy_name: str | None = None
    version_no: int | None = None
    symbol: str
    name: str
    prev_close_krw: int | None = None
    price_krw: int | None = None
    ask1_krw: int | None = None
    bid1_krw: int | None = None
    line_label: str | None = None
    line_krw: int | None = None
    or_high_krw: int | None = None
    or_low_krw: int | None = None
    gap_pct: float | None = None
    distance_pct: float | None = None
    state: str
    actionable: bool = True
    skip_reason: str | None = None
    entry_price_krw: int | None = None
    qty: int = 0
    stop_krw: int | None = None
    trail_krw: int | None = None
    pnl_pct: float | None = None
    updated_at: str | None = None


class DaytradeAssignmentView(BaseModel):
    assignment_id: str
    account_id: str
    account_alias: str
    version_id: str
    strategy_key: str
    strategy_name: str
    version_no: int
    version_status: str
    watch_group_id: str | None
    watch_group_name: str | None
    symbol_count: int
    budget_krw: str
    max_positions: int
    enabled: bool
    params: dict
    backtest_run_id: str | None
    backtest_return_pct: float | None
    backtest_profit_factor: float | None
    backtest_mdd_pct: float | None


class DaytradeSessionView(BaseModel):
    status: Literal["idle", "connecting", "connected", "reconnecting", "error", "stopped"]
    ws_connected: bool
    subscribed_count: int
    tick_count: int
    last_tick_at: datetime | None
    heartbeat_at: datetime | None
    active_mode: Literal["shadow", "live"]
    last_error: str | None
    watchlist_state: list[DaytradeWatchRow]


class DaytradeEventView(BaseModel):
    event_id: str
    trade_date: date
    symbol: str
    name: str
    mode: Literal["shadow", "live"]
    event_type: Literal["signal", "entry", "exit", "skip", "error"]
    reason: str
    trigger_price_krw: str | None
    quoted_price_krw: str | None
    fill_price_krw: str | None
    slippage_bps: str | None
    qty: int
    pnl_krw: str | None
    return_pct: str | None
    latency_ms: int | None
    created_at: datetime


class DaytradeSummaryView(BaseModel):
    trade_date: date
    entries: int
    exits: int
    skips: int
    avg_slippage_bps: float | None
    avg_latency_ms: float | None
    net_pnl_krw: str
    shadow_day_pnl_krw: str | None
    shadow_day_exits: int


class DaytradeAccountOption(BaseModel):
    account_id: str
    account_alias: str
    broker: str
    environment: str
    connection_status: str


class DaytradeVersionOption(BaseModel):
    version_id: str
    strategy_id: str
    strategy_key: str
    strategy_name: str
    version_no: int
    status: str
    note: str
    params: dict
    backtest_run_id: str | None
    backtest_return_pct: float | None
    backtest_profit_factor: float | None
    backtest_mdd_pct: float | None


class DaytradeGroupOption(BaseModel):
    group_id: str
    name: str
    symbol_count: int


class DaytradeDashboardResponse(BaseModel):
    today: date
    config: DaytradeConfigView
    session: DaytradeSessionView
    summary: DaytradeSummaryView
    events: list[DaytradeEventView]
    assignments: list[DaytradeAssignmentView]
    accounts: list[DaytradeAccountOption]
    versions: list[DaytradeVersionOption]
    groups: list[DaytradeGroupOption]


class DaytradeConfigUpdate(BaseModel):
    enabled: bool = Field(description="실시간 WebSocket 단타 엔진 활성화 여부")
    mode: Literal["shadow", "live"] = Field(description="shadow(주문 미전송 실틱 검증) 또는 live(실전 주문)")
    account_id: int | None = Field(default=None, description="연결된 한국투자증권 계좌 ID")
    version_id: int | None = Field(default=None, description="사용할 단타 전략 버전 ID")
    watch_group_id: int | None = Field(default=None, description="구독할 ETF 관심 그룹 ID")
    budget_krw: Decimal = Field(gt=0, description="단타 전용 예산 (원)")
    max_positions: int = Field(ge=1, le=10, description="동시 보유 최대 종목 수 (1~10)")


class DaytradeEventsResponse(BaseModel):
    trade_date: date
    events: list[DaytradeEventView]


def _ensure_config(db: Session, user_id: int) -> DaytradeConfig:
    cfg = db.scalar(select(DaytradeConfig).where(DaytradeConfig.user_id == user_id))
    if cfg:
        return cfg
    # Safe defaults: disabled, shadow mode, pre-linked to first connected KIS account, passed etf_ws_orb, and 1X ETF group.
    acct = db.scalar(
        select(Account)
        .where(Account.user_id == user_id, Account.broker == "kis", Account.connection_status == "connected")
        .order_by(Account.account_id)
        .limit(1)
    )
    strat = db.scalar(select(Strategy).where(Strategy.key == "etf_ws_orb"))
    ver = None
    if strat:
        ver = db.scalar(
            select(StrategyVersion)
            .where(StrategyVersion.strategy_id == strat.strategy_id, StrategyVersion.status == "passed")
            .order_by(desc(StrategyVersion.version_no))
            .limit(1)
        )
    group = db.scalar(
        select(WatchGroup)
        .where(WatchGroup.user_id == user_id, WatchGroup.name == "ETF 단타 1X 고변동 10종")
        .limit(1)
    )
    cfg = DaytradeConfig(
        user_id=user_id,
        enabled=False,
        mode="shadow",
        account_id=acct.account_id if acct else None,
        version_id=ver.version_id if ver else None,
        watch_group_id=group.group_id if group else None,
        budget_krw=Decimal("1000000"),
        max_positions=3,
    )
    db.add(cfg)
    db.flush()
    db.add(DaytradeSession(config_id=cfg.config_id, status="stopped", active_mode="shadow", watchlist_state=[]))
    db.commit()
    return cfg


def _config_view(cfg: DaytradeConfig) -> DaytradeConfigView:
    return DaytradeConfigView(
        config_id=str(cfg.config_id),
        enabled=cfg.enabled,
        mode=cfg.mode,
        account_id=str(cfg.account_id) if cfg.account_id else None,
        version_id=str(cfg.version_id) if cfg.version_id else None,
        watch_group_id=str(cfg.watch_group_id) if cfg.watch_group_id else None,
        budget_krw=str(int(cfg.budget_krw)),
        max_positions=cfg.max_positions,
        updated_at=cfg.updated_at,
    )


def _event_view(ev: DaytradeEvent) -> DaytradeEventView:
    return DaytradeEventView(
        event_id=str(ev.event_id),
        trade_date=ev.trade_date,
        symbol=ev.symbol,
        name=ev.name,
        mode=ev.mode,
        event_type=ev.event_type,
        reason=ev.reason,
        trigger_price_krw=str(ev.trigger_price_krw) if ev.trigger_price_krw is not None else None,
        quoted_price_krw=str(ev.quoted_price_krw) if ev.quoted_price_krw is not None else None,
        fill_price_krw=str(ev.fill_price_krw) if ev.fill_price_krw is not None else None,
        slippage_bps=str(ev.slippage_bps) if ev.slippage_bps is not None else None,
        qty=ev.qty,
        pnl_krw=str(ev.pnl_krw) if ev.pnl_krw is not None else None,
        return_pct=str(ev.return_pct) if ev.return_pct is not None else None,
        latency_ms=ev.latency_ms,
        created_at=ev.created_at,
    )


def _daytrade_versions(db: Session, user_id: int) -> list[DaytradeVersionOption]:
    ws_keys = [k for k, m in bt_service.STRATEGIES.items() if getattr(m, "EXECUTION_MODE", "") == "ws_daytrade"]
    if not ws_keys:
        return []
    strats = list(db.scalars(select(Strategy).where(Strategy.key.in_(ws_keys)).order_by(Strategy.strategy_id)))
    out: list[DaytradeVersionOption] = []
    for s in strats:
        versions = list(db.scalars(select(StrategyVersion).where(StrategyVersion.strategy_id == s.strategy_id).order_by(desc(StrategyVersion.version_no))))
        for v in versions:
            run = db.scalar(
                select(BacktestRun)
                .where(BacktestRun.user_id == user_id, BacktestRun.version_id == v.version_id, BacktestRun.status == "succeeded")
                .order_by(desc(BacktestRun.purpose == "formal"), desc(BacktestRun.run_id))
                .limit(1)
            )
            m = (run.metrics or {}) if run else {}
            out.append(
                DaytradeVersionOption(
                    version_id=str(v.version_id),
                    strategy_id=str(s.strategy_id),
                    strategy_key=s.key,
                    strategy_name=s.name,
                    version_no=v.version_no,
                    status=v.status,
                    note=v.note,
                    params=v.params or {},
                    backtest_run_id=str(run.run_id) if run else None,
                    backtest_return_pct=m.get("return_pct"),
                    backtest_profit_factor=m.get("profit_factor"),
                    backtest_mdd_pct=m.get("max_drawdown_pct"),
                )
            )
    return out


def _daytrade_assignments(db: Session, user_id: int) -> list[DaytradeAssignmentView]:
    rows = db.execute(
        select(StrategyAssignment, StrategyVersion, Strategy, Account)
        .join(StrategyVersion, StrategyAssignment.version_id == StrategyVersion.version_id)
        .join(Strategy, StrategyVersion.strategy_id == Strategy.strategy_id)
        .join(Account, StrategyAssignment.account_id == Account.account_id)
        .where(Account.user_id == user_id)
        .order_by(desc(StrategyAssignment.enabled), StrategyAssignment.assignment_id)
    ).all()
    out: list[DaytradeAssignmentView] = []
    for assign, ver, strat, acct in rows:
        mod = bt_service.STRATEGIES.get(strat.key)
        hold_days = int((ver.params or {}).get("hold_days", 1) or 0)
        if getattr(mod, "EXECUTION_MODE", "") != "ws_daytrade" and hold_days != 0:
            continue
        grp = db.get(WatchGroup, assign.watch_group_id) if assign.watch_group_id else None
        cnt = len(list(db.scalars(select(WatchItem.symbol).where(WatchItem.group_id == grp.group_id)))) if grp else 0
        run = db.scalar(
            select(BacktestRun)
            .where(BacktestRun.user_id == user_id, BacktestRun.version_id == ver.version_id, BacktestRun.status == "succeeded")
            .order_by(desc(BacktestRun.purpose == "formal"), desc(BacktestRun.run_id))
            .limit(1)
        )
        m = (run.metrics or {}) if run else {}
        out.append(
            DaytradeAssignmentView(
                assignment_id=str(assign.assignment_id),
                account_id=str(acct.account_id),
                account_alias=acct.account_alias,
                version_id=str(ver.version_id),
                strategy_key=strat.key,
                strategy_name=strat.name,
                version_no=ver.version_no,
                version_status=ver.status,
                watch_group_id=str(grp.group_id) if grp else None,
                watch_group_name=grp.name if grp else None,
                symbol_count=cnt,
                budget_krw=str(int(sizing.budget(db, assign))),
                max_positions=assign.max_positions,
                enabled=assign.enabled,
                params=ver.params or {},
                backtest_run_id=str(run.run_id) if run else None,
                backtest_return_pct=m.get("return_pct"),
                backtest_profit_factor=m.get("profit_factor"),
                backtest_mdd_pct=m.get("max_drawdown_pct"),
            )
        )
    return out


def _is_exit(event: DaytradeEvent | type[DaytradeEvent]):
    """Use the same exit condition for a SQL aggregate and a loaded event."""
    return event.event_type == "exit"


def _pnl_krw(total: Decimal | int | None) -> str:
    return str(round(total or 0))


def _day_events(db: Session, config_id: int, day: date, mode_filter: str | None) -> tuple[list[DaytradeEvent], int, str | None]:
    day_events = select(DaytradeEvent).where(DaytradeEvent.config_id == config_id, DaytradeEvent.trade_date == day)
    shadow = (
        day_events.with_only_columns(func.count().label("exits"), func.count(DaytradeEvent.pnl_krw).label("known"),
                                     func.sum(DaytradeEvent.pnl_krw).label("pnl"))
        .where(DaytradeEvent.mode == "shadow", _is_exit(DaytradeEvent)).subquery()
    )
    if mode_filter in ("shadow", "live"):
        day_events = day_events.where(DaytradeEvent.mode == mode_filter)
    recent = aliased(DaytradeEvent, day_events.order_by(DaytradeEvent.event_id.desc()).limit(200).subquery())
    # One snapshot, including the aggregate when the selected mode has no events.
    rows = db.execute(
        select(shadow, recent).select_from(shadow).outerjoin(recent, true()).order_by(recent.event_id.desc())
    ).all()
    exits, known, pnl, _ = rows[0]
    return [row for _, _, _, row in rows if row is not None], exits, _pnl_krw(pnl) if known == exits else None


def _build_dashboard(db: Session, user_id: int, today: date, day: date, mode_filter: str | None = None) -> DaytradeDashboardResponse:
    cfg = _ensure_config(db, user_id)
    sess = db.get(DaytradeSession, cfg.config_id)
    if not sess:
        sess = DaytradeSession(config_id=cfg.config_id, status="stopped", active_mode=cfg.mode, watchlist_state=[])
        db.add(sess)
        db.commit()

    events, shadow_exits, shadow_pnl = _day_events(db, cfg.config_id, day, mode_filter)

    entries = sum(1 for e in events if e.event_type == "entry")
    exits = [e for e in events if _is_exit(e)]
    skips = sum(1 for e in events if e.event_type == "skip")
    slips = [float(e.slippage_bps) for e in events if e.slippage_bps is not None and e.event_type in ("entry", "exit")]
    lats = [int(e.latency_ms) for e in events if e.latency_ms is not None and e.event_type in ("entry", "exit")]
    pnl_sum = sum(e.pnl_krw or Decimal(0) for e in exits)

    accounts = list(db.scalars(select(Account).where(Account.user_id == user_id, Account.broker == "kis").order_by(Account.account_id)))
    groups = list(db.scalars(select(WatchGroup).where(WatchGroup.user_id == user_id).order_by(WatchGroup.group_id)))
    group_counts: dict[int, int] = {}
    for gid in [g.group_id for g in groups]:
        group_counts[gid] = len(list(db.scalars(select(WatchItem.symbol).where(WatchItem.group_id == gid))))

    return DaytradeDashboardResponse(
        today=today,
        config=_config_view(cfg),
        session=DaytradeSessionView(
            status=sess.status,
            ws_connected=sess.ws_connected,
            subscribed_count=sess.subscribed_count,
            tick_count=sess.tick_count,
            last_tick_at=sess.last_tick_at,
            heartbeat_at=sess.heartbeat_at,
            active_mode=sess.active_mode,
            last_error=sess.last_error,
            watchlist_state=[DaytradeWatchRow(**r) for r in (sess.watchlist_state or []) if isinstance(r, dict)],
        ),
        summary=DaytradeSummaryView(
            trade_date=day,
            entries=entries,
            exits=len(exits),
            skips=skips,
            avg_slippage_bps=round(sum(slips) / len(slips), 2) if slips else None,
            avg_latency_ms=round(sum(lats) / len(lats), 1) if lats else None,
            net_pnl_krw=_pnl_krw(pnl_sum),
            shadow_day_pnl_krw=shadow_pnl,
            shadow_day_exits=shadow_exits,
        ),
        events=[_event_view(e) for e in events],
        assignments=_daytrade_assignments(db, user_id),
        accounts=[
            DaytradeAccountOption(
                account_id=str(a.account_id),
                account_alias=a.account_alias,
                broker=a.broker,
                environment=a.environment,
                connection_status=a.connection_status,
            )
            for a in accounts
        ],
        versions=_daytrade_versions(db, user_id),
        groups=[
            DaytradeGroupOption(group_id=str(g.group_id), name=g.name, symbol_count=group_counts.get(g.group_id, 0))
            for g in groups
        ],
    )


@router.get("/daytrade", response_model=DaytradeDashboardResponse)
def get_daytrade(
    trade_date: date | None = Query(default=None, description="조회할 거래일 (기본값 오늘)"),
    mode: Literal["shadow", "live"] | None = Query(default=None, description="이벤트 모드 필터"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    today = now().astimezone(KST).date()
    return _build_dashboard(db, user.user_id, today, trade_date or today, mode)


@router.put("/daytrade/config", response_model=DaytradeConfigView)
def update_daytrade_config(
    body: DaytradeConfigUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    cfg = _ensure_config(db, user.user_id)
    has_active_assign = any(a.enabled for a in _daytrade_assignments(db, user.user_id))
    if body.account_id is not None:
        acct = db.get(Account, body.account_id)
        if not acct or acct.user_id != user.user_id:
            raise ApiError(404, "account_not_found", field="account_id")
        if acct.broker != "kis":
            raise ApiError(422, "broker_orders_unsupported", field="account_id")
        if body.enabled and acct.connection_status != "connected":
            raise ApiError(409, "account_disconnected", field="account_id")
    elif body.enabled and not has_active_assign:
        raise ApiError(422, "invalid_input", field="account_id")

    if body.version_id is not None:
        ver = db.get(StrategyVersion, body.version_id)
        strat = db.get(Strategy, ver.strategy_id) if ver else None
        if not ver or not strat or strat.owner_user_id not in (None, user.user_id):
            raise ApiError(404, "version_not_found", field="version_id")
        mod = bt_service.STRATEGIES.get(strat.key)
        if not mod or getattr(mod, "EXECUTION_MODE", "") != "ws_daytrade":
            raise ApiError(422, "invalid_input", field="version_id")
        if body.mode == "live" and ver.status != "passed":
            raise ApiError(409, "version_not_passed", field="version_id")
    elif body.enabled and not has_active_assign:
        raise ApiError(422, "invalid_input", field="version_id")

    if body.watch_group_id is not None:
        grp = db.get(WatchGroup, body.watch_group_id)
        if not grp or grp.user_id != user.user_id:
            raise ApiError(404, "group_not_found", field="watch_group_id")
        cnt = len(list(db.scalars(select(WatchItem.symbol).where(WatchItem.group_id == grp.group_id))))
        if cnt == 0:
            raise ApiError(422, "group_empty", field="watch_group_id")
        if cnt > 40:
            raise ApiError(422, "group_too_large", field="watch_group_id")
    elif body.enabled and not has_active_assign:
        raise ApiError(422, "invalid_input", field="watch_group_id")

    before = _config_view(cfg).model_dump(mode="json")
    cfg.enabled = body.enabled
    cfg.mode = body.mode
    cfg.account_id = body.account_id
    cfg.version_id = body.version_id
    cfg.watch_group_id = body.watch_group_id
    cfg.budget_krw = body.budget_krw
    cfg.max_positions = body.max_positions
    db.flush()
    after = _config_view(cfg).model_dump(mode="json")
    audit.record(
        db,
        action="daytrade.config.update",
        outcome="succeeded",
        user_id=user.user_id,
        target_type="daytrade_config",
        target_id=str(cfg.config_id),
        account_id=cfg.account_id,
        changes={"before": before, "after": after},
    )
    db.commit()
    db.refresh(cfg)
    return _config_view(cfg)


@router.get("/daytrade/events", response_model=DaytradeEventsResponse)
def list_daytrade_events(
    trade_date: date | None = Query(default=None, description="조회할 거래일 (기본값 오늘)"),
    mode: Literal["shadow", "live"] | None = Query(default=None, description="이벤트 모드 필터"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    cfg = _ensure_config(db, user.user_id)
    day = trade_date or now().astimezone(KST).date()
    q = select(DaytradeEvent).where(DaytradeEvent.config_id == cfg.config_id, DaytradeEvent.trade_date == day)
    if mode in ("shadow", "live"):
        q = q.where(DaytradeEvent.mode == mode)
    rows = list(db.scalars(q.order_by(desc(DaytradeEvent.event_id)).limit(200)))
    return DaytradeEventsResponse(trade_date=day, events=[_event_view(r) for r in rows])
