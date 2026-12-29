"""Daily strategy briefing sent to notification channels at market open and close.

Answers the investor's core question at a glance: did today's strategies run, which ones are active,
what was sold at a profit or a loss, and what is still held.
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import notify
from ..backtest import service
from ..brokers.base import KST
from ..models import (
    Account,
    AccountTradingSetting,
    DaytradeConfig,
    DaytradeEvent,
    DaytradeSession,
    NotificationChannel,
    Strategy,
    StrategyAssignment,
    StrategyVersion,
    TradePlan,
)
from . import executor

# Sent once shortly after opening auction + initial swing planning, and once right after market close.
OPEN_AT = time(9, 10)
CLOSE_AT = time(15, 35)


def _mode_of(strategy_key: str) -> str:
    if not service.STRATEGIES.has(strategy_key):
        return "스윙"
    mode = getattr(service.STRATEGIES[strategy_key], "EXECUTION_MODE", "")
    if mode == "ws_daytrade":
        return "단타"
    if mode == "auction_overnight":
        return "오버나잇"
    return "스윙"


def _won(amount: float) -> str:
    rounded = int(round(amount))
    sign = "+" if rounded > 0 else "-" if rounded < 0 else ""
    return f"{sign}{abs(rounded):,}원"


def build(db: Session, user_id: int, day: date, slot: Literal["open", "close", "now"]) -> str:
    """Formats a concise daily strategy briefing for one user on `day`."""
    slot_title = {"open": "장 시작", "close": "장 마감", "now": "지금"}[slot]
    lines: list[str] = []

    halted = executor.control(db).halted
    accounts = list(
        db.scalars(
            select(Account).where(Account.user_id == user_id).order_by(Account.account_id)
        ).all()
    )
    account_ids = [a.account_id for a in accounts]
    settings_map = {
        s.account_id: s
        for s in db.scalars(
            select(AccountTradingSetting).where(AccountTradingSetting.account_id.in_(account_ids or [0]))
        ).all()
    }

    if halted:
        lines.append("모든 자동 주문을 멈춰 둔 상태입니다.")

    active_accounts = [a for a in accounts if a.auto_sell_enabled or (settings_map.get(a.account_id) and settings_map[a.account_id].auto_enabled)]
    if not active_accounts:
        lines.append("자동매매를 켠 계좌가 없습니다.")

    dt_cfg = db.scalar(select(DaytradeConfig).where(DaytradeConfig.user_id == user_id))
    dt_sess = db.get(DaytradeSession, dt_cfg.config_id) if dt_cfg else None
    dt_events = (
        list(
            db.scalars(
                select(DaytradeEvent).where(
                    DaytradeEvent.config_id == dt_cfg.config_id,
                    DaytradeEvent.trade_date == day,
                )
            ).all()
        )
        if dt_cfg
        else []
    )
    if dt_cfg:
        if dt_cfg.enabled:
            mode_label = "실전 주문" if dt_cfg.mode == "live" else "주문 없이 시험"
            sub = dt_sess.subscribed_count if dt_sess else 0
            lines.append(f"실시간 단타: 켜짐 ({mode_label}, {sub}종목을 봅니다)")
        else:
            lines.append("실시간 단타: 꺼짐")

    assignments = list(
        db.scalars(
            select(StrategyAssignment)
            .where(
                StrategyAssignment.account_id.in_(account_ids or [0]),
                StrategyAssignment.enabled.is_(True),
            )
            .order_by(StrategyAssignment.assignment_id)
        ).all()
    )
    plans = list(
        db.scalars(
            select(TradePlan)
            .where(TradePlan.account_id.in_(account_ids or [0]), TradePlan.trade_date == day)
            .order_by(TradePlan.plan_id)
        ).all()
    )
    if not assignments:
        lines.append("켜진 전략 배정이 없습니다. 전략 배정 화면에서 배정을 켜세요.")
    else:
        quiet: list[str] = []
        watch_rows = (dt_sess.watchlist_state or []) if dt_sess else []
        for a in assignments:
            ver = db.get(StrategyVersion, a.version_id)
            strat = db.get(Strategy, ver.strategy_id) if ver else None
            name = f"{strat.name} v{ver.version_no}" if strat and ver else f"배정 #{a.assignment_id}"
            kind = _mode_of(strat.key) if strat else "스윙"

            if kind == "단타":
                my_watch = [r for r in watch_rows if str(r.get("assignment_id", "")) == str(a.assignment_id)]
                active_w = sum(1 for r in my_watch if r.get("actionable", True))
                bought = sum(1 for p in plans if p.bought_krw > 0 and (p.assignment_id == a.assignment_id or (p.assignment_id is None and p.version_id == a.version_id)))
                watching = active_w if dt_cfg and dt_cfg.enabled else 0
                if not bought and not watching:
                    quiet.append(name)
                    continue
                detail = ", ".join([*([f"{bought}번 샀습니다"] if bought else []), *([f"{watching}종목을 보는 중"] if watching else [])])
                lines.append(f"- {name}: {detail}")
                continue

            my_plans = [p for p in plans if p.assignment_id == a.assignment_id]
            if my_plans:
                waiting = sum(1 for p in my_plans if p.state in ("waiting", "entering"))
                holding = sum(1 for p in my_plans if p.state in ("holding", "exiting"))
                filled_closed = sum(1 for p in my_plans if p.state == "closed" and float(p.bought_krw or 0) > 0)
                expired = sum(1 for p in my_plans if p.state == "closed" and float(p.bought_krw or 0) == 0)
                parts = []
                if holding:
                    parts.append(f"보유 {holding}건")
                if filled_closed:
                    parts.append(f"청산 {filled_closed}건")
                if waiting:
                    parts.append(f"대기 {waiting}건")
                if expired:
                    parts.append(f"신호 없음 {expired}건")
                detail = ", ".join(parts)
            elif kind == "오버나잇" and slot == "open":
                detail = "15:22에 살 종목을 고릅니다"
            else:
                quiet.append(name)
                continue
            lines.append(f"- {name}: {detail}")
        if quiet:
            lines.append(f"{'나머지 ' if len(quiet) < len(assignments) else ''}전략 {len(quiet)}개는 오늘 산 것이 없습니다.")

    # A swing plan of an earlier day counts too: while it is held, and on the day it is sold out.
    start = datetime.combine(day, time(0), KST)
    traded = [p for p in db.scalars(select(TradePlan).where(
        TradePlan.account_id.in_(account_ids or [0]), TradePlan.version_id.is_not(None), TradePlan.bought_krw > 0,
        or_(TradePlan.trade_date == day, TradePlan.closed_at >= start, TradePlan.state.in_(executor.OPEN_STATES))).order_by(TradePlan.plan_id))]
    held = [p for p in traded if p.held_qty > 0]
    sold = [p for p in traded if p.held_qty == 0]
    earned = sum(float(p.sold_krw - p.bought_krw) for p in sold)
    if sold:
        title = f"{day.month}월 {day.day}일 {slot_title}: 오늘 판 손익 {_won(earned) or '0원'}"
    else:
        title = f"{day.month}월 {day.day}일 {slot_title}: " + (f"가진 종목 {len(held)}개" if held else "오늘 사고판 종목이 없습니다" if slot != "open" else "전략이 돌고 있습니다" if assignments and not halted else "전략이 돌지 않습니다")
    results = [f"- {p.name or p.symbol} {_won(float(p.sold_krw - p.bought_krw))}" for p in sold]
    if held:
        results.append("아직 가진 종목: " + ", ".join(f"{p.name or p.symbol} {p.held_qty}주" for p in held))
    if sold:
        results.append("수수료와 세금을 빼기 전입니다.")
    if dt_events and dt_cfg and dt_cfg.mode != "live":
        exits = [e for e in dt_events if e.event_type == "exit"]
        entries = sum(1 for e in dt_events if e.event_type == "entry")
        pnl = sum(float(e.pnl_krw or 0) for e in exits)
        lines.append(f"주문 없이 시험한 단타: 매수 {entries}번, 매도 {len(exits)}번" + (f", 손익 {_won(pnl)}" if exits else ""))
    return "\n".join([title, *results, *lines])


def emit_due(db: Session, moment: datetime, market_is_open: bool) -> int:
    """Enqueues open (09:10) and close (15:35) daily briefings once per trading day per subscribed user."""
    if not market_is_open:
        return 0
    local = moment.astimezone(KST)
    slots: list[Literal["open", "close"]] = []
    if local.time() >= OPEN_AT:
        slots.append("open")
    if local.time() >= CLOSE_AT:
        slots.append("close")
    if not slots:
        return 0

    day = local.date()
    channels = db.scalars(
        select(NotificationChannel).where(NotificationChannel.enabled.is_(True))
    ).all()
    user_ids = sorted({c.user_id for c in channels if "daily_briefing" in (c.events or [])})
    emitted = 0
    for user_id in user_ids:
        for slot in slots:
            dedupe = f"daily_briefing:{user_id}:{day.isoformat()}:{slot}"
            before = db.scalar(select(notify.Notification.notification_id).where(notify.Notification.dedupe_key == dedupe))
            if before is not None:
                continue
            text = build(db, user_id, day, slot)
            notify.emit(db, user_id, "daily_briefing", text, dedupe=dedupe)
            emitted += 1
    return emitted
