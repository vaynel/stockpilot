"""The switches of automatic trading and what the plans are doing."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, brokers, sync
from ..auth import current_user, now
from ..db import get_db
from ..errors import ApiError
from ..backtest import service
from ..market import bars
from ..models import Account, AccountRatioLimit, AccountStop, AccountTradingSetting, AssignmentRatioLimit, MarketDay, OrderIntent, Strategy, StrategyAssignment, StrategyVersion, TradeCandidate, TradePlan, User, WatchGroup
from ..trading import executor, planner, screen, sizing
from .accounts import owned

router = APIRouter()


def account_body(db: Session, account: Account) -> dict:
    setting = db.get(AccountTradingSetting, account.account_id)
    stop = executor.open_stop(db, account.account_id)
    return {"account_id": str(account.account_id), "account_alias": account.account_alias, "broker": account.broker, "connection_status": account.connection_status,
            # False for a Kiwoom account while the server's Kiwoom order switch is off.
            "orders_supported": brokers.orders_blocked(account.broker) is None,
            "auto_enabled": bool(setting and setting.auto_enabled), "max_order_krw": setting.max_order_krw if setting else None,
            "daily_loss_limit_krw": setting.daily_loss_limit_krw if setting else None,
            # The share of the account that one order may be, what the account was worth at its last reading, and the amount in force.
            "max_order_pct": sizing.max_order_pct(db, account.account_id), "equity_krw": sizing.equity(db, account.account_id),
            "max_order_applied_krw": sizing.max_order(db, setting) if setting else None,
            "stop": {"stop_id": str(stop.stop_id), "stop_type": stop.stop_type, "reason": stop.reason, "occurred_at": stop.occurred_at} if stop else None}


def last_day(db: Session, start: date, hold_days: int) -> date:
    """The day a plan bought on `start` sells by its closing time: `hold_days` trading days later. Unknown days count when weekdays."""
    known = dict(db.execute(select(MarketDay.day, MarketDay.is_open).where(MarketDay.day > start, MarketDay.day <= start + timedelta(days=hold_days * 2 + 14))).all())
    day, count = start, 0
    while count < hold_days:
        day += timedelta(days=1)
        count += known.get(day, day.weekday() < 5)
    return day


def schedule(db: Session, plan: TradePlan, price: tuple[float, str] | None) -> dict:
    """When the plan buys, when it sells and when it ends, in prices and times the screen can show as they are."""
    version = db.get(StrategyVersion, plan.version_id) if plan.version_id else None
    params = (version.params if version else None) or {}
    line = plan.line_price_krw
    if line is None and plan.assignment_id:
        line = db.scalar(select(TradeCandidate.line_krw).where(TradeCandidate.assignment_id == plan.assignment_id, TradeCandidate.trade_date == plan.trade_date,
                                                                TradeCandidate.symbol == plan.symbol))
    # The price bought at. Before the buy it is the line: the prices that sell it are then what they would be if it bought there.
    entry = plan.avg_entry_krw or (Decimal(str(line)) if line is not None and plan.state == "waiting" else None)
    pct = lambda key: Decimal(str(params.get(key) or 0))  # noqa: E731
    be, step2, step2_trail = pct("be_activate_pct"), pct("step2_activate_pct"), pct("step2_trail_pct")
    highest = plan.highest_krw or entry
    return {
        # Entering: the price to close above and the window of the strategy. A plan made by hand has neither.
        "line_krw": line, "entry_from": params.get("entry_from"), "entry_until": params.get("entry_until"),
        "price_krw": price[0] if price else None, "price_at": price[1] if price else None,
        "entry_price_krw": round(entry) if entry else None, "estimated": plan.avg_entry_krw is None,
        # Holding: the prices that sell it, and the day and time it is sold at the latest.
        "stop_price_krw": round(entry * (1 - plan.stop_pct / 100)) if entry else None,
        "trail_price_krw": round(highest * (1 - plan.trail_pct / 100)) if entry and plan.trail_pct > 0 else None,
        "breakeven_from_krw": round(entry * (1 + be / 100)) if entry and be > 0 else None,
        "step2_from_krw": round(entry * (1 + step2 / 100)) if entry and step2 > 0 else None, "step2_trail_pct": step2_trail if step2 > 0 else None,
        "exit_day": last_day(db, plan.trade_date, plan.hold_days), "exit_time": plan.exit_time,
    }


def plan_body(plan: TradePlan, db: Session | None = None, prices: dict | None = None) -> dict:
    return {**({"schedule": schedule(db, plan, (prices or {}).get(plan.symbol))} if db is not None else {}),"plan_id": str(plan.plan_id), "account_id": str(plan.account_id), "trade_date": plan.trade_date, "symbol": plan.symbol, "name": plan.name or plan.symbol,
            "state": plan.state, "close_reason": plan.close_reason, "held_qty": plan.held_qty, "avg_entry_krw": plan.avg_entry_krw, "bought_krw": plan.bought_krw, "sold_krw": plan.sold_krw,
            "stop_pct": plan.stop_pct, "trail_pct": plan.trail_pct, "exit_time": plan.exit_time, "hold_days": plan.hold_days, "created_at": plan.created_at, "closed_at": plan.closed_at,
            "orders": [{"intent_id": str(i.intent_id), "purpose": i.purpose, "side": i.side, "qty": i.qty, "limit_price_krw": i.limit_price_krw, "status": i.status,
                        "hold_reason": i.hold_reason, "reason": i.reason, "broker_order_no": i.broker_order_no, "filled_qty": i.applied_qty, "order_id": str(i.order_id) if i.order_id else None}
                       for i in plan.intents],
            "events": [{"at": e.at, "kind": e.kind, "detail": e.detail} for e in plan.events]}


@router.get("/trading")
def read_trading(day: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    control = executor.control(db)
    db.commit()
    accounts = db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)).all()
    shown = day or executor.today()
    plans = db.scalars(select(TradePlan).where(TradePlan.account_id.in_([a.account_id for a in accounts] or [0]), 
                                                # Plans of the day, and swing plans of earlier days that are still open.
                                                (TradePlan.trade_date == shown) | ((TradePlan.trade_date < shown) & TradePlan.state.in_(executor.OPEN_STATES))).order_by(TradePlan.plan_id.desc())).all()
    # The last price of the stocks still in play, so the screen can say how far each is from its line or its stop.
    prices = bars.last_closes(sorted({p.symbol for p in plans if p.state != "closed"}), shown)
    return {"halted": control.halted, "reason": control.reason, "changed_at": control.changed_at, "watcher_seen_at": control.watcher_seen_at, "accounts": [account_body(db, a) for a in accounts], "plans": [plan_body(p, db, prices) for p in plans]}


class HoldingCheck(BaseModel):
    symbol: str
    name: str
    plan_qty: int = Field(description="열려 있는 매매 계획이 보유한다고 적은 수량의 합")
    broker_qty: int = Field(description="증권사 잔고의 보유 수량")
    sellable_qty: int = Field(description="증권사가 팔 수 있다고 한 수량")
    diff_qty: int = Field(description="증권사 수량에서 계획 수량을 뺀 값")
    status: Literal["match", "broker_less", "broker_more", "outside"] = Field(description="match: 같다. broker_less: 증권사가 계획보다 적다. broker_more: 증권사가 계획보다 많다. outside: 계획 없이 증권사에만 있다")
    plan_ids: list[str]


class AccountCheck(BaseModel):
    account_id: str
    account_alias: str
    broker: str
    as_of: datetime | None = Field(description="견준 증권사 잔고를 읽은 시각. 읽은 적이 없으면 null")
    sync_status: str | None
    sync_error: str | None = Field(description="마지막 읽기가 실패했으면 그 오류. 그때 as_of는 마지막으로 성공한 읽기의 시각이다")
    mismatched: int = Field(description="broker_less와 broker_more인 종목 수")
    outside: int = Field(description="계획 없이 증권사에만 있는 종목 수")
    holdings: list[HoldingCheck]


class Reconciliation(BaseModel):
    checked_at: datetime
    mismatched: int
    accounts: list[AccountCheck]


def check_account(db: Session, account: Account) -> dict:
    """What the open plans of the account say they hold next to the newest balance read from the broker. It reads only."""
    snapshot = sync.latest_snapshot(db, account.account_id)
    held = {p.symbol: p for p in snapshot.positions} if snapshot else {}
    plans: dict[str, list[TradePlan]] = {}
    for plan in db.scalars(select(TradePlan).where(TradePlan.account_id == account.account_id, TradePlan.state.in_(executor.OPEN_STATES), TradePlan.held_qty > 0).order_by(TradePlan.plan_id)):
        plans.setdefault(plan.symbol, []).append(plan)
    rows = []
    for symbol in sorted(set(held) | set(plans)):
        ours, theirs = sum(p.held_qty for p in plans.get(symbol, [])), held[symbol].position_qty if symbol in held else 0
        status = "outside" if not ours else "match" if ours == theirs else "broker_less" if theirs < ours else "broker_more"
        rows.append({"symbol": symbol, "name": held[symbol].name if symbol in held else plans[symbol][0].name or symbol, "plan_qty": ours, "broker_qty": theirs,
                     "sellable_qty": held[symbol].sellable_qty if symbol in held else 0, "diff_qty": theirs - ours, "status": status, "plan_ids": [str(p.plan_id) for p in plans.get(symbol, [])]})
    order = {"broker_less": 0, "broker_more": 1, "match": 2, "outside": 3}
    rows.sort(key=lambda r: (order[r["status"]], r["symbol"]))
    return {"account_id": str(account.account_id), "account_alias": account.account_alias, "broker": account.broker, "as_of": snapshot.as_of if snapshot else None,
            "sync_status": account.sync_status, "sync_error": account.sync_error, "mismatched": sum(r["status"] in ("broker_less", "broker_more") for r in rows),
            "outside": sum(r["status"] == "outside" for r in rows), "holdings": rows}


@router.get("/trading/reconciliation", response_model=Reconciliation)
def read_reconciliation(account_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    accounts = [owned(db, user, account_id)] if account_id else db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)).all()
    checked = [check_account(db, a) for a in accounts]
    return {"checked_at": now(), "mismatched": sum(a["mismatched"] for a in checked), "accounts": checked}


class ControlInput(BaseModel):
    halted: bool
    reason: str = Field(default="", max_length=200)


@router.put("/trading/control")
def set_control(body: ControlInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Halts every automatic order, or lifts the halt. Lifting it sends nothing by itself: each account has its own switch."""
    control = executor.control(db)
    audit.record(db, action="trading.halt" if body.halted else "trading.resume", outcome="succeeded", user_id=user.user_id, target_type="trading_control",
                 changes={"halted": [control.halted, body.halted]})
    control.halted, control.reason, control.changed_at = body.halted, body.reason.strip() or None, now()
    db.commit()
    return {"halted": control.halted, "reason": control.reason, "changed_at": control.changed_at}


class SettingInput(BaseModel):
    auto_enabled: bool
    max_order_krw: Decimal = Field(gt=0, le=100_000_000)
    daily_loss_limit_krw: Decimal | None = Field(default=None, gt=0)
    # A share of what the account is worth, in percent. When given it takes the place of max_order_krw, which stays as
    # the amount to fall back on while the account has no reading. Leave it out for a fixed amount.
    max_order_pct: Decimal | None = Field(default=None, gt=0, le=100)


def store_share(db: Session, model, key, column: str, pct: Decimal | None) -> Decimal | None:
    """Writes or removes a share and returns the one that was there."""
    row = db.get(model, key)
    before = getattr(row, column) if row else None
    if pct is None:
        if row:
            db.delete(row)
    elif row:
        setattr(row, column, pct)
        row.updated_at = now()
    else:
        db.add(model(**{model.__table__.primary_key.columns.keys()[0]: key, column: pct}))
    db.flush()
    return before


@router.put("/accounts/{account_id}/trading")
def set_account_trading(account_id: str, body: SettingInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    if body.auto_enabled and brokers.orders_blocked(account.broker) == "broker_orders_unsupported":
        raise ApiError(422, "broker_orders_unsupported", "auto_enabled")
    if body.auto_enabled and brokers.orders_blocked(account.broker) == "kiwoom_orders_disabled":
        raise ApiError(422, "kiwoom_orders_disabled", "auto_enabled")
    if body.auto_enabled and account.connection_status != "connected":
        raise ApiError(409, "account_disconnected", "account_id")
    setting = db.get(AccountTradingSetting, account.account_id)
    before = {"auto_enabled": bool(setting and setting.auto_enabled), "max_order_krw": str(setting.max_order_krw) if setting else None,
              "daily_loss_limit_krw": str(setting.daily_loss_limit_krw) if setting and setting.daily_loss_limit_krw is not None else None}
    if not setting:
        setting = AccountTradingSetting(account_id=account.account_id, max_order_krw=body.max_order_krw)
        db.add(setting)
    setting.auto_enabled, setting.max_order_krw, setting.daily_loss_limit_krw, setting.updated_at = body.auto_enabled, body.max_order_krw, body.daily_loss_limit_krw, now()
    db.flush()
    share = store_share(db, AccountRatioLimit, account.account_id, "max_order_pct", body.max_order_pct)
    if share != body.max_order_pct:
        audit.record(db, action="trading.max_order_pct", outcome="succeeded", user_id=user.user_id, target_type="account", target_id=str(account.account_id), account_id=account.account_id,
                     changes={"max_order_pct": [str(share) if share is not None else None, str(body.max_order_pct) if body.max_order_pct is not None else None]})
    audit.record(db, action="trading.account_on" if body.auto_enabled else "trading.account_off", outcome="succeeded", user_id=user.user_id, target_type="account",
                 target_id=str(account.account_id), account_id=account.account_id,
                 changes={"auto_enabled": [before["auto_enabled"], body.auto_enabled], "max_order_krw": [before["max_order_krw"], str(body.max_order_krw)],
                          "daily_loss_limit_krw": [before["daily_loss_limit_krw"], str(body.daily_loss_limit_krw) if body.daily_loss_limit_krw is not None else None]})
    db.commit()
    return account_body(db, account)


@router.post("/accounts/{account_id}/trading/stops/{stop_id}/resolution")
def resolve_stop(account_id: str, stop_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The investor has looked at an automatic stop and lets the account trade again."""
    account = owned(db, user, account_id)
    stop = db.get(AccountStop, int(stop_id)) if stop_id.isdigit() else None
    if not stop or stop.account_id != account.account_id:
        raise ApiError(404, "stop_not_found", "stop_id")
    if not stop.resolved_at:
        stop.resolved_at = now()
        audit.record(db, action="trading.stop_resolved", outcome="succeeded", user_id=user.user_id, target_type="account_stop", target_id=stop_id, account_id=account.account_id,
                     reason_code=stop.stop_type)
    db.commit()
    return account_body(db, account)


def working_money(db: Session, a: StrategyAssignment) -> tuple[Decimal, Decimal]:
    """What the assignment has at work, and what it could still put into a new entry.

    At work: what its open plans hold at cost, and what their entry orders may still buy, as the check before an order
    counts it. Still free: the budget less that, and never more than the broker says the account can buy.
    """
    plans = db.scalars(select(TradePlan).where(TradePlan.assignment_id == a.assignment_id, TradePlan.state.in_(("entering", "holding", "exiting")))).all()
    pending = db.scalar(select(func.coalesce(func.sum(OrderIntent.limit_price_krw * (OrderIntent.qty - OrderIntent.applied_qty)), 0)).where(
        OrderIntent.plan_id.in_([p.plan_id for p in plans] or [0]), OrderIntent.purpose == "entry", OrderIntent.status.in_(("sending", "unknown", "accepted"))))
    used = sum(((p.avg_entry_krw or 0) * p.held_qty for p in plans), Decimal(0)) + pending
    snapshot = sync.latest_snapshot(db, a.account_id)
    power = snapshot.buying_power_krw if snapshot and snapshot.buying_power_krw is not None else Decimal(0)
    return used, max(Decimal(0), min(sizing.budget(db, a) - used, power))


def assignment_body(db: Session, a: StrategyAssignment) -> dict:
    used, available = working_money(db, a)
    version = db.get(StrategyVersion, a.version_id)
    strategy = db.get(Strategy, version.strategy_id)
    group = db.get(WatchGroup, a.watch_group_id) if a.watch_group_id else None
    account = db.get(Account, a.account_id)
    wide = a.universe == "bars_all"
    candidates = db.scalar(select(func.count()).select_from(TradeCandidate).where(TradeCandidate.assignment_id == a.assignment_id, TradeCandidate.trade_date == executor.today())) if wide else None
    today = [p.state for p in db.scalars(select(TradePlan).where(TradePlan.assignment_id == a.assignment_id, TradePlan.trade_date == executor.today()))]
    return {"assignment_id": str(a.assignment_id), "account_id": str(a.account_id), "account_alias": account.account_alias, "version_id": str(version.version_id),
            "strategy_name": strategy.name, "version_no": version.version_no, "version_status": version.status,
            "universe": a.universe, "watch_group_id": str(group.group_id) if group else None, "watch_group_name": group.name if group else None,
            # A wide assignment counts every stock with minute bars. Its candidates are the stocks today's daily bars let through.
            "symbol_count": len(bars.symbols(date.today())) if wide else len(group.items) if group else 0, "candidates_today": candidates,
            # False while the daily bars of the last trading day are missing: a wide assignment then chooses nothing.
            "candidates_ready": screen.ready(db, executor.today(), planner.last_session(db, executor.today())) if wide else None,
            "budget_krw": a.budget_krw, "max_positions": a.max_positions, "enabled": a.enabled, "created_at": a.created_at,
            # The budget as a share of the account, and the amount in force now. Without a share the two amounts are the same.
            "budget_pct": sizing.budget_pct(db, a.assignment_id), "budget_applied_krw": sizing.budget(db, a),
            # What is at work now, and what a new entry could still use: the rest of the budget, capped by the account's buying power.
            "used_krw": used, "available_krw": available,
            "plans_today": len(today), "plans_open": sum(state != "closed" for state in today)}


def own_assignment(db: Session, user: User, assignment_id: str) -> StrategyAssignment:
    found = db.get(StrategyAssignment, int(assignment_id)) if assignment_id.isdigit() else None
    if not found or db.get(Account, found.account_id).user_id != user.user_id:
        raise ApiError(404, "assignment_not_found", "assignment_id")
    return found


class AssignmentInput(BaseModel):
    account_id: str
    version_id: str
    # watch_group: the stocks of `watch_group_id`. bars_all: every stock that has minute bars.
    universe: Literal["watch_group", "bars_all"] = "watch_group"
    watch_group_id: str | None = None
    budget_krw: Decimal = Field(gt=0, le=1_000_000_000)
    # A share of what the account is worth, in percent. When given it takes the place of budget_krw, which stays as the
    # amount to fall back on while the account has no reading. Leave it out for a fixed budget.
    budget_pct: Decimal | None = Field(default=None, gt=0, le=100)
    max_positions: int = Field(ge=1, le=10)
    enabled: bool = True


def checked(db: Session, user: User, body: AssignmentInput) -> tuple[Account, StrategyVersion, WatchGroup | None]:
    account = owned(db, user, body.account_id)
    version = db.get(StrategyVersion, int(body.version_id)) if body.version_id.isdigit() else None
    if not version:
        raise ApiError(404, "version_not_found", "version_id")
    # The backtest is the gate: only a version whose formal backtest passed may trade.
    if version.status != "passed":
        raise ApiError(422, "version_not_passed", "version_id")
    if body.universe == "bars_all":
        # A wide assignment plans only stocks near their line, so the strategy must know its line before the open.
        if not screen.supports(service.STRATEGIES[db.get(Strategy, version.strategy_id).key]):
            raise ApiError(422, "wide_not_supported", "universe")
        return account, version, None
    group = db.get(WatchGroup, int(body.watch_group_id)) if (body.watch_group_id or "").isdigit() else None
    if not group or group.user_id != user.user_id:
        raise ApiError(404, "group_not_found", "watch_group_id")
    if not group.items:
        raise ApiError(422, "group_empty", "watch_group_id")
    if len(group.items) > planner.GROUP_LIMIT:
        raise ApiError(422, "group_too_large", "watch_group_id", detail=str(planner.GROUP_LIMIT))
    return account, version, group


@router.get("/assignments")
def list_assignments(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = db.scalars(select(Account.account_id).where(Account.user_id == user.user_id)).all()
    found = db.scalars(select(StrategyAssignment).where(StrategyAssignment.account_id.in_(ids or [0])).order_by(StrategyAssignment.assignment_id)).all()
    return {"assignments": [assignment_body(db, a) for a in found], "group_limit": planner.GROUP_LIMIT,
            # What a wide assignment would cover, and which strategies can run wide.
            "wide_symbol_count": len(bars.symbols(date.today())), "wide_strategy_keys": sorted(key for key in db.scalars(select(Strategy.key)) if service.STRATEGIES.has(key) and screen.supports(service.STRATEGIES[key]))}


@router.post("/assignments", status_code=201)
def add_assignment(body: AssignmentInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account, version, group = checked(db, user, body)
    twin = db.scalar(select(StrategyAssignment).where(StrategyAssignment.account_id == account.account_id, StrategyAssignment.version_id == version.version_id,
                                                      StrategyAssignment.universe == body.universe, *([StrategyAssignment.watch_group_id == group.group_id] if group else [])))
    if twin:
        raise ApiError(409, "assignment_exists", "watch_group_id" if group else "universe")
    made = StrategyAssignment(account_id=account.account_id, version_id=version.version_id, universe=body.universe, watch_group_id=group.group_id if group else None, budget_krw=body.budget_krw, max_positions=body.max_positions, enabled=body.enabled)
    db.add(made)
    db.flush()
    store_share(db, AssignmentRatioLimit, made.assignment_id, "budget_pct", body.budget_pct)
    audit.record(db, action="assignment.create", outcome="succeeded", user_id=user.user_id, target_type="assignment", target_id=str(made.assignment_id), account_id=account.account_id,
                 changes={"budget_krw": [None, str(body.budget_krw)], **({"budget_pct": [None, str(body.budget_pct)]} if body.budget_pct is not None else {}), "max_positions": [None, body.max_positions], "version_id": [None, str(version.version_id)], "universe": [None, body.universe]})
    db.commit()
    return assignment_body(db, made)


@router.put("/assignments/{assignment_id}")
def change_assignment(assignment_id: str, body: AssignmentInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Changes the budget, the number of positions, the stocks or the switch. The account and the version stay: another version is another assignment."""
    found = own_assignment(db, user, assignment_id)
    if body.account_id != str(found.account_id) or body.version_id != str(found.version_id):
        raise ApiError(422, "assignment_fixed", "version_id")
    # Switching an assignment off must always work, whatever became of its version or group.
    group_id, universe = found.watch_group_id, found.universe
    if body.enabled:
        group = checked(db, user, body)[2]
        group_id, universe = group.group_id if group else None, body.universe
    share = store_share(db, AssignmentRatioLimit, found.assignment_id, "budget_pct", body.budget_pct)
    audit.record(db, action="assignment.change", outcome="succeeded", user_id=user.user_id, target_type="assignment", target_id=assignment_id, account_id=found.account_id,
                 changes={"budget_krw": [str(found.budget_krw), str(body.budget_krw)],
                          **({"budget_pct": [str(share) if share is not None else None, str(body.budget_pct) if body.budget_pct is not None else None]} if share != body.budget_pct else {}), "max_positions": [found.max_positions, body.max_positions], "enabled": [found.enabled, body.enabled], "universe": [found.universe, universe]})
    found.budget_krw, found.max_positions, found.enabled, found.watch_group_id, found.universe = body.budget_krw, body.max_positions, body.enabled, group_id, universe
    db.commit()
    return assignment_body(db, found)


@router.delete("/assignments/{assignment_id}", status_code=204)
def remove_assignment(assignment_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = own_assignment(db, user, assignment_id)
    busy = db.scalar(select(TradePlan.plan_id).where(TradePlan.assignment_id == found.assignment_id, TradePlan.state.in_(("entering", "holding", "exiting"))).limit(1))
    if busy:
        # Its plans still hold shares or orders. They need the budget of the assignment until they close.
        raise ApiError(409, "assignment_busy", "assignment_id")
    for plan in db.scalars(select(TradePlan).where(TradePlan.assignment_id == found.assignment_id, TradePlan.state == "waiting")):
        executor.close(db, plan, "manual")
    audit.record(db, action="assignment.delete", outcome="succeeded", user_id=user.user_id, target_type="assignment", target_id=assignment_id, account_id=found.account_id)
    db.delete(found)
    db.commit()
