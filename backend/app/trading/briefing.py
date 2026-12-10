"""Daily strategy briefing sent to notification channels at market open and close.

Answers the investor's core question at a glance: did today's strategies run, which ones are active,
how many plans or daytrade symbols are watched, and what filled or was skipped.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time
from typing import Literal

from sqlalchemy import select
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
    TradePlanSkip,
)
from . import executor

# Sent once shortly after opening auction + initial swing planning, and once right after market close.
OPEN_AT = time(9, 10)
CLOSE_AT = time(15, 35)

SKIP_LABELS: dict[str, str] = {
    "restricted": "거래 제한 종목",
    "risk_disclosure": "위험 공시",
    "not_eligible": "조건 미충족",
    "price_break": "가격 기준 변동",
    "no_history": "일봉 부족",
    "held": "이미 보유 중",
    "over_limit": "감시 한도 초과",
    "not_near": "선 근처에 오지 않음",
    "no_quote": "시세 조회 실패",
}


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
    slot_title = {"open": "장 시작", "close": "장 마감", "now": "현황"}[slot]
    lines = [f"[오늘의 전략 브리핑] {day:%Y.%m.%d} {slot_title}"]

    halted = executor.control(db).halted
    accounts = list(
        db.scalars(
            select(Account).where(Account.user_id == user_id).order_by(Account.account_id)
        ).all()
    )
    account_ids = [a.account_id for a in accounts]
    account_map = {a.account_id: a for a in accounts}
    settings_map = {
        s.account_id: s
        for s in db.scalars(
            select(AccountTradingSetting).where(AccountTradingSetting.account_id.in_(account_ids or [0]))
        ).all()
    }

    lines.append("전체 상태: 전체 정지 중 (자동 주문 중단)" if halted else "전체 상태: 주문 가능")

    active_accounts = []
    for a in accounts:
        st = settings_map.get(a.account_id)
        auto_buy = bool(st and st.auto_enabled)
        auto_sell = bool(a.auto_sell_enabled)
        if auto_buy or auto_sell:
            buy = "매수 켜짐" if auto_buy else "매수 꺼짐"
            sell = "매도 켜짐" if auto_sell else "매도 꺼짐"
            active_accounts.append(f"{a.account_alias} ({buy}, {sell})")
    lines.append("자동매매 계좌: " + (", ".join(active_accounts) if active_accounts else "켜진 계좌 없음"))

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
            mode_label = "실전 주문" if dt_cfg.mode == "live" else "섀도우 검증"
            sub = dt_sess.subscribed_count if dt_sess else 0
            lines.append(f"실시간 단타 엔진: 켜짐 ({mode_label}, 구독 {sub}종목)")
        else:
            lines.append("실시간 단타 엔진: 꺼짐")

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
    skips = list(
        db.scalars(
            select(TradePlanSkip).where(
                TradePlanSkip.account_id.in_(account_ids or [0]),
                TradePlanSkip.trade_date == day,
            )
        ).all()
    )

    lines.append("")
    if not assignments:
        lines.append("켜진 전략 배정이 없습니다. 전략 배정 화면에서 배정을 켜세요.")
    else:
        lines.append(f"실행 중인 전략 ({len(assignments)}개)")
        watch_rows = (dt_sess.watchlist_state or []) if dt_sess else []
        for a in assignments:
            ver = db.get(StrategyVersion, a.version_id)
            strat = db.get(Strategy, ver.strategy_id) if ver else None
            name = f"{strat.name} v{ver.version_no}" if strat and ver else f"배정 #{a.assignment_id}"
            kind = _mode_of(strat.key) if strat else "스윙"
            alias = account_map[a.account_id].account_alias if a.account_id in account_map else ""

            if kind == "단타":
                my_watch = [r for r in watch_rows if str(r.get("assignment_id", "")) == str(a.assignment_id)]
                active_w = sum(1 for r in my_watch if r.get("actionable", True))
                if not dt_cfg or not dt_cfg.enabled:
                    detail = "엔진 꺼짐"
                else:
                    detail = f"감시 {active_w}종목" if my_watch else "감시 대기"
                lines.append(f"- [{kind}] {name} ({alias}): {detail}")
                continue

            my_plans = [p for p in plans if p.assignment_id == a.assignment_id]
            my_skips = [s for s in skips if s.assignment_id == a.assignment_id]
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
                detail = f"계획 {len(my_plans)}건 (" + ", ".join(parts) + ")"
            elif my_skips:
                top_reason, top_count = Counter(s.reason for s in my_skips).most_common(1)[0]
                label = SKIP_LABELS.get(top_reason, top_reason)
                detail = f"계획 0건 (후보 제외 {len(my_skips)}건, 주요 사유: {label} {top_count}건)"
            elif kind == "오버나잇" and slot == "open":
                detail = "장 마감 동시호가(15:22) 진입 대기"
            else:
                detail = "오늘 생성된 계획 없음"
            lines.append(f"- [{kind}] {name} ({alias}): {detail}")

    traded_plans = sum(1 for p in plans if float(p.bought_krw or 0) > 0)
    holding_plans = sum(1 for p in plans if p.state in ("holding", "exiting"))
    lines.append("")
    lines.append(
        f"오늘 회차 요약: 전체 {len(plans)}건, 매매 체결 {traded_plans}건, 보유 중 {holding_plans}건, 후보 제외 {len(skips)}건"
    )
    if dt_events:
        entries = sum(1 for e in dt_events if e.event_type == "entry")
        exits = [e for e in dt_events if e.event_type == "exit"]
        pnl = sum(float(e.pnl_krw or 0) for e in exits)
        lines.append(
            f"실시간 단타 기록: 진입 {entries}건, 청산 {len(exits)}건"
            + (f", 손익 {_won(pnl)}" if exits else "")
        )
    return "\n".join(lines)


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
