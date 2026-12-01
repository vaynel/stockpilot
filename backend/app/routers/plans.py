"""The record of trade plans: what each one decided and did, and the same day played again from the stored bars.

A plan is one attempt of a strategy at one stock on one day. The screens call it a round (회차). The replay runs the
backtest engine over the plan's stock and day with the plan's version and budget, sends nothing, and lays its answer
beside what really happened.
"""
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..auth import current_user
from ..backtest import engine, service
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..market import investors
from ..models import SKIP_REASONS, Account, AccountTradingSetting, Strategy, StrategyVersion, TradeCandidate, TradePlan, TradePlanSkip, User
from ..trading import executor

router = APIRouter()
# The longest stretch of days one request may list.
MAX_DAYS = 92
# Two prices this close count as the same: the replay fills at the open of a minute, the broker a little off it.
PRICE_TOLERANCE_PCT = 0.5


class PlanRow(BaseModel):
    plan_id: str
    trade_date: date
    account_id: str
    account_alias: str
    symbol: str
    name: str
    strategy_name: str | None = Field(description="전략의 이름. 직접 만든 계획은 `null`이다.")
    version_no: int | None
    state: str = Field(description="`waiting`, `entering`, `holding`, `exiting`, `closed`")
    close_reason: str | None
    signal_at: str | None = Field(description="진입 신호가 난 분 (`HH:MM`). 신호가 없었으면 `null`이다.")
    entry_qty: int = Field(description="산 수량")
    bought_krw: float
    sold_krw: float
    pnl_krw: float | None = Field(description="판 금액에서 산 금액을 뺀 값. 수수료와 세금을 빼기 전이다. 끝나지 않았거나 사지 않았으면 `null`이다.")
    closed_at: datetime | None


class PlanList(BaseModel):
    start: date
    end: date
    plans: list[PlanRow]


class PlanEvent(BaseModel):
    at: datetime
    kind: str
    detail: dict | None


class PlanOrder(BaseModel):
    intent_id: str
    purpose: str = Field(description="`entry` 또는 `exit`")
    side: str
    qty: int
    limit_price_krw: float
    status: str
    hold_reason: str | None
    reason: str | None
    filled_qty: int
    order_id: str | None = Field(description="증권사 주문 기록의 번호. 주문 상세로 가는 데 쓴다.")


class PlanRecord(PlanRow):
    budget_krw: float
    line_price_krw: float | None = Field(description="넘어야 하는 선. 신호가 난 뒤에 적힌다.")
    candidate_line_krw: float | None = Field(description="아침에 후보로 고를 때의 선. 넓은 대상 배정의 계획에만 있다.")
    chase_limit_krw: float | None
    atr_pct: float | None = Field(description="계획을 만들 때의 ATR 비율 (%)")
    stop_pct: float
    trail_pct: float
    exit_time: str
    hold_days: int
    avg_entry_krw: float | None
    avg_exit_krw: float | None
    signal_price_krw: float | None = Field(description="신호가 난 분의 종가")
    skip_reason: str | None = Field(description="신호가 났지만 사지 않은 까닭. `chase` 또는 `size`다.")
    created_at: datetime
    events: list[PlanEvent]
    orders: list[PlanOrder]


class ReplayRow(BaseModel):
    label: str
    actual: str
    replayed: str
    verdict: Literal["same", "different", "info"] = Field(description="`info`는 견주지 않고 보여 주기만 하는 줄이다.")


class Replay(BaseModel):
    plan_id: str
    ready: bool = Field(description="재생할 자료가 있었는지")
    missing: str | None = Field(description="재생하지 못한 까닭. `no_version`, `no_bars`")
    traded: bool = Field(description="재생에서 샀는지")
    skipped: dict[str, int] = Field(description="재생이 신호를 버린 까닭과 그 수")
    rows: list[ReplayRow]
    first_difference: str | None = Field(description="처음으로 다른 줄의 이름")


def own(db: Session, user: User, plan_id: str) -> TradePlan:
    plan = db.get(TradePlan, int(plan_id)) if plan_id.isdigit() else None
    if not plan or db.get(Account, plan.account_id).user_id != user.user_id:
        raise ApiError(404, "plan_not_found", "plan_id")
    return plan


def detail_of(plan: TradePlan, kind: str) -> dict | None:
    return next((e.detail or {} for e in plan.events if e.kind == kind), None)


def row(db: Session, plan: TradePlan) -> dict:
    version = db.get(StrategyVersion, plan.version_id) if plan.version_id else None
    strategy = db.get(Strategy, version.strategy_id) if version else None
    signal = detail_of(plan, "signal")
    bought = sum(i.applied_qty for i in plan.intents if i.purpose == "entry")
    done = plan.state == "closed" and bought > 0
    return {"plan_id": str(plan.plan_id), "trade_date": plan.trade_date, "account_id": str(plan.account_id), "account_alias": db.get(Account, plan.account_id).account_alias,
            "symbol": plan.symbol, "name": plan.name or plan.symbol, "strategy_name": strategy.name if strategy else None, "version_no": version.version_no if version else None,
            "state": plan.state, "close_reason": plan.close_reason, "signal_at": signal.get("minute") if signal else None, "entry_qty": bought,
            "bought_krw": plan.bought_krw, "sold_krw": plan.sold_krw, "pnl_krw": plan.sold_krw - plan.bought_krw if done else None, "closed_at": plan.closed_at}


def record(db: Session, plan: TradePlan) -> dict:
    signal, skipped, created = detail_of(plan, "signal"), detail_of(plan, "signal_skipped"), detail_of(plan, "created")
    sold = sum(i.applied_qty for i in plan.intents if i.purpose == "exit")
    line = db.scalar(select(TradeCandidate.line_krw).where(TradeCandidate.assignment_id == plan.assignment_id, TradeCandidate.trade_date == plan.trade_date, TradeCandidate.symbol == plan.symbol)) if plan.assignment_id else None
    return {**row(db, plan), "budget_krw": plan.budget_krw, "line_price_krw": plan.line_price_krw, "candidate_line_krw": line, "chase_limit_krw": plan.chase_limit_krw,
            "atr_pct": (created or {}).get("atr_pct"), "stop_pct": plan.stop_pct, "trail_pct": plan.trail_pct, "exit_time": plan.exit_time, "hold_days": plan.hold_days,
            "avg_entry_krw": plan.avg_entry_krw, "avg_exit_krw": plan.sold_krw / sold if sold else None,
            "signal_price_krw": (signal or skipped or {}).get("price"), "skip_reason": (skipped or {}).get("reason"), "created_at": plan.created_at,
            "events": [{"at": e.at, "kind": e.kind, "detail": e.detail} for e in plan.events],
            "orders": [{"intent_id": str(i.intent_id), "purpose": i.purpose, "side": i.side, "qty": i.qty, "limit_price_krw": i.limit_price_krw, "status": i.status, "hold_reason": i.hold_reason,
                        "reason": i.reason, "filled_qty": i.applied_qty, "order_id": str(i.order_id) if i.order_id else None} for i in plan.intents]}


@router.get("/trading/plans", response_model=PlanList)
def list_plans(start: date | None = None, end: date | None = None, account_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Plans by the day they were made, newest first. Without dates: the last seven days."""
    end = end or executor.today()
    start = start or end - timedelta(days=6)
    if start > end or (end - start).days > MAX_DAYS:
        raise ApiError(422, "invalid_period", "start")
    accounts = db.scalars(select(Account.account_id).where(Account.user_id == user.user_id)).all()
    if account_id:
        if not account_id.isdigit() or int(account_id) not in accounts:
            raise ApiError(404, "account_not_found", "account_id")
        accounts = [int(account_id)]
    plans = db.scalars(select(TradePlan).where(TradePlan.account_id.in_(accounts or [0]), TradePlan.trade_date >= start, TradePlan.trade_date <= end).order_by(TradePlan.trade_date.desc(), TradePlan.plan_id.desc())).all()
    return {"start": start, "end": end, "plans": [row(db, p) for p in plans]}


SkipReason = Literal["restricted", "not_eligible", "price_break", "no_history", "held", "over_limit", "not_near", "no_quote"]
# A candidate whose price never came near its line is the usual case of a wide assignment, so it is listed last.
SKIP_ORDER = ("restricted", "not_eligible", "price_break", "no_history", "held", "over_limit", "no_quote", "not_near")
assert set(SKIP_ORDER) == set(SKIP_REASONS)


class SkipQuery(BaseModel):
    start: date | None = Field(default=None, description="첫 날. 주지 않으면 `end`의 6일 전이다.")
    end: date | None = Field(default=None, description="마지막 날. 주지 않으면 오늘이다.")
    account_id: str | None = Field(default=None, description="이 계좌의 후보만 본다.")
    reason: SkipReason | None = Field(default=None, description="이 사유의 후보만 본다.")
    limit: int = Field(default=500, ge=1, le=2000, description="한 번에 받는 줄 수")


class SkipRow(BaseModel):
    skip_id: str
    trade_date: date
    account_id: str
    account_alias: str
    assignment_id: str | None = Field(description="후보를 본 배정. 배정을 삭제했으면 `null`이다.")
    symbol: str
    name: str
    strategy_name: str
    version_no: int
    reason: SkipReason = Field(description="계획이 되지 않은 까닭. 그날 마지막으로 본 때의 것이다.")
    line_krw: float | None = Field(description="넘어야 했던 선. 넓은 대상 배정의 후보에만 있다.")
    limit: int | None = Field(description="`over_limit`일 때 배정이 볼 수 있는 종목이나 계획의 수")
    noted_at: datetime = Field(description="이 사유를 적은 시각")


class SkipList(BaseModel):
    start: date
    end: date
    total: int = Field(description="조건에 맞는 후보의 수. `skips`가 `limit`에서 잘렸는지 알 수 있다.")
    counts: dict[str, int] = Field(description="사유마다의 수. `reason`으로 좁히기 전의 값이다.")
    skips: list[SkipRow]


@router.get("/trading/skipped-candidates", response_model=SkipList)
def list_skipped(query: Annotated[SkipQuery, Query()], user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Candidates that did not become a plan, by day, newest first. Within a day the rarer reasons come first."""
    end = query.end or executor.today()
    start = query.start or end - timedelta(days=6)
    if start > end or (end - start).days > MAX_DAYS:
        raise ApiError(422, "invalid_period", "start")
    accounts = dict(db.execute(select(Account.account_id, Account.account_alias).where(Account.user_id == user.user_id)).all())
    chosen = list(accounts)
    if query.account_id:
        if not query.account_id.isdigit() or int(query.account_id) not in accounts:
            raise ApiError(404, "account_not_found", "account_id")
        chosen = [int(query.account_id)]
    within = [TradePlanSkip.account_id.in_(chosen or [0]), TradePlanSkip.trade_date >= start, TradePlanSkip.trade_date <= end]
    counts = dict(db.execute(select(TradePlanSkip.reason, func.count()).where(*within).group_by(TradePlanSkip.reason)).all())
    if query.reason:
        within.append(TradePlanSkip.reason == query.reason)
    order = case({reason: place for place, reason in enumerate(SKIP_ORDER)}, value=TradePlanSkip.reason)
    found = db.execute(select(TradePlanSkip, StrategyVersion.version_no, Strategy.name).join(StrategyVersion, StrategyVersion.version_id == TradePlanSkip.version_id)
                       .join(Strategy, Strategy.strategy_id == StrategyVersion.strategy_id).where(*within)
                       .order_by(TradePlanSkip.trade_date.desc(), order, TradePlanSkip.symbol, TradePlanSkip.skip_id).limit(query.limit)).all()
    return {"start": start, "end": end, "total": counts.get(query.reason, 0) if query.reason else sum(counts.values()), "counts": {reason: counts[reason] for reason in SKIP_ORDER if reason in counts},
            "skips": [{"skip_id": str(s.skip_id), "trade_date": s.trade_date, "account_id": str(s.account_id), "account_alias": accounts[s.account_id], "assignment_id": str(s.assignment_id) if s.assignment_id else None,
                       "symbol": s.symbol, "name": s.name or s.symbol, "strategy_name": strategy_name, "version_no": version_no, "reason": s.reason,
                       "line_krw": (s.detail or {}).get("line_krw"), "limit": (s.detail or {}).get("limit"), "noted_at": s.updated_at} for s, version_no, strategy_name in found]}


@router.get("/trading/plans/{plan_id}", response_model=PlanRecord)
def read_plan(plan_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return record(db, own(db, user, plan_id))


def money(value) -> str:
    return "없음" if value is None else f"{round(float(value)):,}원"


def close_enough(a, b) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) <= abs(float(b)) * PRICE_TOLERANCE_PCT / 100


@router.post("/trading/plans/{plan_id}/replays", response_model=Replay)
def replay_plan(plan_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Plays the plan's day again from the stored minute bars and compares it with what happened. Nothing is stored or sent."""
    plan = own(db, user, plan_id)
    answer = {"plan_id": str(plan.plan_id), "ready": False, "missing": None, "traded": False, "skipped": {}, "rows": [], "first_difference": None}
    version = db.get(StrategyVersion, plan.version_id) if plan.version_id else None
    if not version:
        return {**answer, "missing": "no_version"}
    module = service.STRATEGIES[db.get(Strategy, version.strategy_id).key]
    params = module.Params(**version.params)
    setting = db.get(AccountTradingSetting, plan.account_id)
    budget = float(plan.budget_krw)
    account = engine.Account(budget_krw=budget, max_order_krw=float(setting.max_order_krw) if setting and setting.max_order_krw else budget, max_positions=1)
    # The days after the entry are needed to play a swing position to its end.
    last = min(plan.trade_date + timedelta(days=plan.hold_days * 2 + 7), datetime.now(KST).date())
    result = engine.run([plan.symbol], plan.trade_date, last, params, account, strategy=module, flows=lambda symbol: investors.flows(db, symbol))
    if not result.days:
        return {**answer, "missing": "no_bars"}
    trade = next((t for t in result.trades if t.day == plan.trade_date), None)
    actual = record(db, plan)
    signal = detail_of(plan, "signal")
    exit_order = next((i for i in reversed(plan.intents) if i.purpose == "exit" and i.applied_qty), None)
    reason = (exit_order.reason if exit_order else None) or (plan.close_reason if actual["entry_qty"] else None)
    rows: list[tuple[str, str, str, str]] = []

    def add(label: str, real, played, same: bool | None = None, show=str) -> None:
        text = lambda value: "없음" if value is None else show(value)  # noqa: E731
        verdict = "info" if same is None else "same" if same else "different"
        rows.append((label, text(real), text(played), verdict))

    add("진입 신호", signal["minute"] if signal else None, trade.signal_at if trade else None, (signal["minute"] if signal else None) == (trade.signal_at if trade else None))
    if signal or trade:
        bought = actual["entry_qty"] or None
        add("수량", bought, trade.qty if trade else None, bought == (trade.qty if trade else None), show=lambda v: f"{v:,}주")
        add("진입가", actual["avg_entry_krw"], trade.entry_price if trade else None, close_enough(actual["avg_entry_krw"], trade.entry_price if trade else None) or (not bought and not trade), show=money)
        add("청산 사유", reason, trade.exit_reason if trade else None, reason == (trade.exit_reason if trade else None))
        add("청산가", actual["avg_exit_krw"], trade.exit_price if trade else None, close_enough(actual["avg_exit_krw"], trade.exit_price if trade else None) or (actual["avg_exit_krw"] is None and not trade), show=money)
        # The real figure is before fees and tax, the replayed one after them: shown, not judged.
        add("손익", actual["pnl_krw"], trade.net_pnl_krw if trade else None, show=money)
    first = next((label for label, _, _, verdict in rows if verdict == "different"), None)
    return {**answer, "ready": True, "traded": bool(trade), "skipped": result.skipped, "first_difference": first,
            "rows": [{"label": label, "actual": real, "replayed": played, "verdict": verdict} for label, real, played, verdict in rows]}
