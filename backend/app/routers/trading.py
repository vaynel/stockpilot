"""The switches of automatic trading and what the plans are doing."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, null, select, tuple_
from sqlalchemy.orm import Session, selectinload

from .. import audit, brokers, sync
from ..auth import current_user, now
from ..brokers.base import KST
from ..config import settings
from ..db import get_db
from ..errors import ApiError
from ..backtest import service
from ..market import bars
from ..models import (Account, AccountCredential, AccountRatioLimit, AccountStop, AccountTradingSetting, AssignmentRatioLimit,
                      MarketDay, Order, OrderIntent, RealizedMatch, Strategy, StrategyAssignment, StrategyVersion,
                      TradeCandidate, TradePlan, TradingControl, User, WatchGroup)
from ..strategy import common as sb
from ..trading import close_stop, executor, planner, screen, sizing, watcher
from .accounts import owned
from .history import day_start

router = APIRouter()


def account_body(db: Session, account: Account) -> dict:
    setting = db.get(AccountTradingSetting, account.account_id)
    stop = executor.open_stop(db, account.account_id)
    return {"account_id": str(account.account_id), "account_alias": account.account_alias, "broker": account.broker, "connection_status": account.connection_status,
            # False for a Kiwoom account while the server's Kiwoom order switch is off.
            "orders_supported": brokers.orders_blocked(account.broker) is None,
            "auto_sell_enabled": account.auto_sell_enabled,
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


def _sell_block_reason(db: Session, plan: TradePlan) -> str | None:
    """Read the automatic exit checks without creating an intent or running the stateful executor gate."""
    if watcher.has_active(db, plan, "exit"):
        return "이미 매도 주문이 진행 중입니다."
    if plan.state != "holding" or plan.held_qty <= 0:
        return "지금은 새 매도 주문을 만들 수 없습니다."
    control = db.get(TradingControl, 1)
    if not control or control.halted:
        return "자동매매가 전체 정지 상태입니다."
    account = db.get(Account, plan.account_id)
    if not account.auto_sell_enabled:
        return "이 계좌의 자동매도가 꺼져 있습니다."
    if account.connection_status != "connected" or db.scalar(select(AccountCredential.account_id).where(
            AccountCredential.account_id == plan.account_id)) is None:
        return "증권사 계좌가 연결되어 있지 않습니다."
    if not close_stop.can_sell(account):
        return "이 증권사로 주문을 보낼 수 없습니다."
    if any(i.status in ("sending", "unknown") for i in plan.intents):
        return "이전 주문의 접수 여부를 확인하고 있습니다."
    return None


def _guard_sale(db: Session, plan: TradePlan, floor: float) -> tuple[int, str | None]:
    blocked = _sell_block_reason(db, plan)
    if blocked:
        return 0, blocked
    entry = float(plan.avg_entry_krw or 0)
    hit = watcher.protection_exit(plan, entry, float(plan.highest_krw or entry), floor)
    if not hit:
        return 0, "매도할 수량이 없습니다."
    snapshot = sync.latest_snapshot(db, plan.account_id)
    sellable = next((p.sellable_qty for p in snapshot.positions if p.symbol == plan.symbol), 0) if snapshot else 0
    if sellable <= 0:
        return 0, "증권사 잔고에 매도 가능한 주식이 없습니다." if snapshot else "증권사 잔고를 확인할 수 없습니다."
    reason = "고정 손절이 수익 보전보다 먼저 적용됩니다." if hit[0] == "stop" else None
    return min(hit[1], sellable), reason


def _close_stop_target(db: Session, plan: TradePlan) -> int | None:
    rule = plan.close_stop
    if not rule or "target_qty" not in rule:
        return None
    moment = now()
    local = moment.astimezone(KST)
    if rule.get("order_day") != local.date().isoformat():
        return None
    if not rule.get("pending") or not time(9) <= local.time() < watcher.CLOSE:
        return 0
    if _sell_block_reason(db, plan):
        return 0
    qty = close_stop.available_quantity(db, plan, moment)
    if qty is not None:
        return qty
    # The worker waits both for a fresh balance and for shares reserved by other orders.
    snapshot = sync.latest_snapshot(db, plan.account_id)
    return 0 if snapshot and abs(moment - snapshot.as_of) <= close_stop.FRESH else None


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
    guard_floor, guard_next = None, None
    guard_pct, guard_qty, guard_reason = None, 0, None
    if entry and plan.profit_guard:
        gf, _, sell_pct, gn = sb.profit_guard_levels(float(entry), float(highest or entry), plan.profit_guard)
        if gf is not None:
            guard_pct = sell_pct
            guard_qty, guard_reason = _guard_sale(db, plan, gf)
        guard_floor = round(gf) if gf is not None else None
        guard_next = round(gn) if gn is not None else None
    return {
        # Entering: the price to close above and the window of the strategy. A plan made by hand has neither.
        "line_krw": line, "entry_from": params.get("entry_from"), "entry_until": params.get("entry_until"),
        "price_krw": price[0] if price else None, "price_at": price[1] if price else None,
        "entry_price_krw": round(entry) if entry else None, "estimated": plan.avg_entry_krw is None,
        # Holding: the prices that sell it, and the day and time it is sold at the latest.
        "stop_price_krw": round(entry * (1 - plan.stop_pct / 100)) if entry and plan.stop_pct > 0 else None,
        "trail_price_krw": round(highest * (1 - plan.trail_pct / 100)) if entry and plan.trail_pct > 0 else None,
        "breakeven_from_krw": round(entry * (1 + be / 100)) if entry and be > 0 else None,
        "step2_from_krw": round(entry * (1 + step2 / 100)) if entry and step2 > 0 else None, "step2_trail_pct": step2_trail if step2 > 0 else None,
        "guard_floor_krw": guard_floor, "guard_next_krw": guard_next,
        "guard_sell_pct": guard_pct, "guard_sell_qty": guard_qty, "guard_sell_reason": guard_reason,
        "close_stop_target_qty": _close_stop_target(db, plan),
        "exit_day": None if (plan.profit_guard or plan.close_stop) and not plan.version_id else last_day(db, plan.trade_date, plan.hold_days),
        "exit_time": None if (plan.profit_guard or plan.close_stop) and not plan.version_id else plan.exit_time,
    }


def plan_body(plan: TradePlan, db: Session | None = None, prices: dict | None = None) -> dict:
    return {**({"schedule": schedule(db, plan, (prices or {}).get(plan.symbol))} if db is not None else {}),"plan_id": str(plan.plan_id), "account_id": str(plan.account_id), "trade_date": plan.trade_date, "symbol": plan.symbol, "name": plan.name or plan.symbol,
            "state": plan.state, "close_reason": plan.close_reason, "held_qty": plan.held_qty, "avg_entry_krw": plan.avg_entry_krw, "bought_krw": plan.bought_krw, "sold_krw": plan.sold_krw,
            "stop_pct": plan.stop_pct, "trail_pct": plan.trail_pct, "exit_time": plan.exit_time, "hold_days": plan.hold_days, "close_stop_sell_pct": (plan.close_stop or {}).get("sell_pct"), "profit_guard": plan.profit_guard, "created_at": plan.created_at, "closed_at": plan.closed_at,
            "orders": [{"intent_id": str(i.intent_id), "purpose": i.purpose, "side": i.side, "qty": i.qty, "limit_price_krw": i.limit_price_krw, "status": i.status,
                        "hold_reason": i.hold_reason, "reason": i.reason, "broker_order_no": i.broker_order_no, "filled_qty": i.applied_qty, "order_id": str(i.order_id) if i.order_id else None}
                       for i in plan.intents],
            "events": [{"at": e.at, "kind": e.kind, "detail": e.detail} for e in plan.events]}


def _plan_net(plan: TradePlan, sales, linked, daily, holdings) -> Decimal | None:
    """Use the matches at sale time. Later balance readings can rewrite both cost fields of the plan."""
    exits = {i.order_id: i.applied_qty for i in plan.intents if i.purpose == "exit" and i.order_id}
    if any(i.applied_qty and not i.order_id for i in plan.intents if i.purpose == "exit"):
        return None
    if plan.sold_krw and not any(exits.values()):
        return None
    entries = {i.order_id for i in plan.intents if i.purpose == "entry" and i.order_id}
    follows_balance = not plan.version_id and not entries and (plan.profit_guard or plan.close_stop)
    # A reduction seen only in the balance must have a corresponding sale in the broker history.
    reductions = sum(max(0, e.detail["held_before"] - e.detail["held"]) for e in plan.events
                     if e.kind == "own_shares_followed" and e.detail and "held_before" in e.detail and "held" in e.detail)
    personal_qty = 0
    net = Decimal(0)
    for day, orders in sales.items():
        own = []
        for order in orders:
            if order.order_id in exits:
                if exits.pop(order.order_id) != order.filled_qty:
                    return None
            elif order.source == "personal":
                at = order.filled_at or order.ordered_at
                matches = linked.get(order.order_id, [])
                matched_entries = {m.entry_order_id for m in matches}
                if matched_entries & entries:
                    # A personal order can sell both this plan's shares and shares bought elsewhere.
                    if not matched_entries <= entries:
                        return None
                else:
                    if not follows_balance or at < plan.created_at or (plan.closed_at and at > plan.closed_at):
                        continue
                    # Another plan held this stock at the time. A balance alone cannot attribute this sale.
                    if any(h.plan_id != plan.plan_id and h.created_at <= at and (not h.closed_at or at <= h.closed_at)
                           for h in holdings):
                        return None
                personal_qty += order.filled_qty
            else:
                continue
            own.append(order)
        if not own:
            continue
        # Broker totals without order numbers can cover several sales, but never split one across plans.
        if all(o.order_id not in linked for o in own):
            matches = daily.get(day, [])
            if len(own) != len(orders) or sum(m.qty for m in matches) != sum(o.filled_qty for o in own):
                return None
            net += sum(m.net_pnl_krw for m in matches)
        else:
            for order in own:
                matches = linked.get(order.order_id, [])
                if sum(m.qty for m in matches) != order.filled_qty:
                    return None
                net += sum(m.net_pnl_krw for m in matches)
    if any(exits.values()) or personal_qty < reductions:
        return None
    if plan.bought_krw and not plan.held_qty and not plan.sold_krw and not personal_qty:
        return None
    if follows_balance and plan.close_reason == "manual" and not plan.held_qty and personal_qty <= reductions:
        return None
    return net


def _realized_by_plan(db: Session, plans: list[TradePlan]) -> dict[int, Decimal | None]:
    if not plans:
        return {}
    pairs = {(p.account_id, p.symbol) for p in plans}
    start = day_start(min(p.trade_date for p in plans))
    sales = defaultdict(lambda: defaultdict(list))
    linked = defaultdict(lambda: defaultdict(list))
    daily = defaultdict(lambda: defaultdict(list))
    holdings = defaultdict(list)
    personal = set()
    for order in db.execute(select(Order.account_id, Order.symbol, Order.order_id, Order.source,
                                   Order.filled_qty, Order.filled_at, Order.ordered_at).where(
            tuple_(Order.account_id, Order.symbol).in_(pairs), Order.side == "sell",
            Order.filled_qty > 0, Order.ordered_at >= start)):
        day = (order.filled_at or order.ordered_at).astimezone(KST).date()
        sales[order.account_id, order.symbol][day].append(order)
        if order.source == "personal":
            personal.add((order.account_id, order.symbol))
    if personal:
        for row in db.execute(select(TradePlan.account_id, TradePlan.symbol, TradePlan.plan_id,
                                     TradePlan.created_at, TradePlan.closed_at).where(
                tuple_(TradePlan.account_id, TradePlan.symbol).in_(personal), TradePlan.bought_krw > 0,
                TradePlan.closed_at.is_(None) | (TradePlan.closed_at >= start))):
            holdings[row.account_id, row.symbol].append(row)
    for match in db.execute(select(RealizedMatch.account_id, RealizedMatch.symbol, RealizedMatch.exit_order_id,
                                   RealizedMatch.entry_order_id, RealizedMatch.exit_at, RealizedMatch.qty,
                                   RealizedMatch.net_pnl_krw).where(
            tuple_(RealizedMatch.account_id, RealizedMatch.symbol).in_(pairs), RealizedMatch.exit_at >= start)):
        key = match.account_id, match.symbol
        if match.exit_order_id is not None:
            linked[key][match.exit_order_id].append(match)
        else:
            daily[key][match.exit_at.astimezone(KST).date()].append(match)
    result = {}
    for plan in plans:
        key = plan.account_id, plan.symbol
        result[plan.plan_id] = _plan_net(plan, sales[key], linked[key], daily[key], holdings[key])
    return result


@router.get("/trading")
def read_trading(day: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    control = executor.control(db)
    db.commit()
    accounts = db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)).all()
    today = executor.today()
    shown = day or today
    ids = [a.account_id for a in accounts]
    closed = db.scalar(select(func.count()).select_from(TradePlan).where(
        TradePlan.account_id.in_(ids), TradePlan.state == "closed",
        TradePlan.closed_at >= day_start(today), TradePlan.closed_at < day_start(today + timedelta(days=1))))
    # Keep the plan's original version even when its assignment changes or is removed.
    rows = db.execute(
        select(TradePlan, StrategyVersion, Strategy.name)
        .options(selectinload(TradePlan.intents), selectinload(TradePlan.events))
        .outerjoin(StrategyVersion, TradePlan.version_id == StrategyVersion.version_id)
        .outerjoin(Strategy, StrategyVersion.strategy_id == Strategy.strategy_id)
        .where(TradePlan.account_id.in_(ids),
               (TradePlan.trade_date == shown) | ((TradePlan.trade_date < shown) & TradePlan.state.in_(executor.OPEN_STATES)))
        .order_by(TradePlan.plan_id.desc())
    ).all()
    prices = bars.last_closes(sorted({plan.symbol for plan, _, _ in rows if plan.state != "closed"}), shown)
    pnl = _realized_by_plan(db, [plan for plan, _, _ in rows])
    plans = [{**plan_body(plan, db, prices), "strategy_name": name, "version_no": version.version_no if version else None,
              "realized_pnl_krw": pnl[plan.plan_id], "realized_known": pnl[plan.plan_id] is not None}
             for plan, version, name in rows]
    return {"halted": control.halted, "reason": control.reason, "changed_at": control.changed_at, "watcher_seen_at": control.watcher_seen_at,
            "accounts": [account_body(db, a) for a in accounts], "plans": plans, "closed_today_count": closed}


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


def require_order_support(account: Account, field: str) -> None:
    blocked = brokers.orders_blocked(account.broker)
    if blocked == "broker_orders_unsupported":
        raise ApiError(422, "broker_orders_unsupported", field)
    if blocked == "kiwoom_orders_disabled":
        raise ApiError(422, "kiwoom_orders_disabled", field)
    if account.connection_status != "connected":
        raise ApiError(409, "account_disconnected", "account_id")


@router.put("/accounts/{account_id}/trading")
def set_account_trading(account_id: str, body: SettingInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    if body.auto_enabled:
        require_order_support(account, "auto_enabled")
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


class SellSetting(BaseModel):
    auto_sell_enabled: bool = Field(description="보유 종목의 자동매도 주문 허용")


@router.put("/accounts/{account_id}/trading/auto-sell", response_model=SellSetting)
def set_auto_sell(account_id: str, body: SellSetting, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    db.refresh(account, with_for_update=True)
    if body.auto_sell_enabled:
        require_order_support(account, "auto_sell_enabled")
    if account.auto_sell_enabled != body.auto_sell_enabled:
        audit.record(db, action="trading.auto_sell", outcome="succeeded", user_id=user.user_id, account_id=account.account_id,
                     target_type="account", target_id=str(account.account_id),
                     changes={"auto_sell_enabled": [account.auto_sell_enabled, body.auto_sell_enabled]})
        account.auto_sell_enabled = body.auto_sell_enabled
    db.commit()
    return body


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
    mod = service.STRATEGIES.get(strategy.key)
    hold_days = int((version.params or {}).get("hold_days", 1) or 0)
    raw_mode = getattr(mod, "EXECUTION_MODE", "")
    if raw_mode == "ws_daytrade" or hold_days == 0:
        exec_mode = "daytrade"
    elif raw_mode == "auction_overnight":
        exec_mode = "overnight"
    else:
        exec_mode = "swing"
    return {"assignment_id": str(a.assignment_id), "account_id": str(a.account_id), "account_alias": account.account_alias, "version_id": str(version.version_id),
            "strategy_key": strategy.key, "strategy_name": strategy.name, "version_no": version.version_no, "version_status": version.status,
            "hold_days": hold_days, "execution_mode": exec_mode,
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
    strategy = db.get(Strategy, version.strategy_id)
    if not strategy or strategy.owner_user_id not in (None, user.user_id):
        raise ApiError(404, "version_not_found", "version_id")
    # The backtest is the gate: only a version whose formal backtest passed may trade.
    if version.status != "passed":
        raise ApiError(422, "version_not_passed", "version_id")
    # An archived strategy was put away on evidence. It is taken out of the archive before it trades again.
    if strategy.archived_at is not None:
        raise ApiError(409, "strategy_archived", "version_id")
    if body.universe == "bars_all":
        # A wide assignment plans only stocks near their line, so the strategy must know its line before the open.
        if not screen.supports(service.STRATEGIES[strategy.key]):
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
    control = db.get(TradingControl, 1)
    assignments = []
    for a in found:
        version = db.get(StrategyVersion, a.version_id)
        row = assignment_body(db, a)
        state, reason = planner.ordering(db, a, version, row["strategy_key"], not control or control.halted)
        assignments.append({**row, "ordering": {"state": state, "reason": reason}})
    return {"assignments": assignments, "group_limit": planner.GROUP_LIMIT,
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


class GuardStepInput(BaseModel):
    trigger_pct: float = Field(gt=0, le=200, description="보호 바닥을 켜는 도달 수익률 (%)")
    floor_pct: float = Field(ge=0, le=200, description="도달 후 내려오면 매도하는 안전선 수익률 (%)")
    sell_pct: float = Field(default=100, ge=1, le=100, description="안전선 이탈 시 매도할 보유 수량 비중 (%, 1~100)")


class GuardInput(BaseModel):
    steps: list[GuardStepInput] = Field(min_length=1, max_length=5, description="계단식 수익 보전 단계 목록 (1~5단계)")
    trail_activate_pct: float = Field(default=10.0, ge=0, le=200, description="고점 대비 추적 청산을 켜는 수익률 (%). 0이면 쓰지 않는다.")
    trail_pct: float = Field(default=4.0, ge=0, le=50, description="추적 청산 발동 후 고점에서 허용하는 하락 폭 (%)")
    trail_sell_pct: float = Field(default=100, ge=1, le=100, description="추적 청산 발동 시 매도할 비중 (%, 1~100)")
    stop_pct: float = Field(default=0.0, ge=0, le=30, description="매입가 아래 고정 손절 폭 (%). 0이면 수익 보전만 쓰고 손절은 걸지 않는다.")


class GuardStepOut(BaseModel):
    trigger_pct: float
    floor_pct: float
    sell_pct: float
    done: bool = False


class GuardConfigOut(BaseModel):
    steps: list[GuardStepOut]
    trail_activate_pct: float
    trail_pct: float
    trail_sell_pct: float
    trail_done: bool = False


class GuardRecord(BaseModel):
    plan_id: str
    account_id: str
    account_alias: str
    orders_supported: bool
    auto_sell_enabled: bool
    symbol: str
    name: str
    state: str
    held_qty: int
    avg_entry_krw: float
    highest_krw: float
    stop_pct: float
    profit_guard: GuardConfigOut
    active_floor_krw: float | None = Field(description="지금 활성화된 가장 높은 안전선 가격(원). 아직 도달 전이면 null")
    active_sell_pct: float | None = Field(description="활성 안전선 이탈 시 매도 비중(%)")
    next_trigger_krw: float | None = Field(description="다음 보호 단계가 켜지는 목표 가격(원)")
    updated_at: datetime


class GuardList(BaseModel):
    guards: list[GuardRecord]


def _guard_record(db: Session, plan: TradePlan) -> dict:
    account = db.get(Account, plan.account_id)
    entry = float(plan.avg_entry_krw or 0)
    highest = float(plan.highest_krw or entry)
    guard = plan.profit_guard or {"steps": [], "trail_activate_pct": 0, "trail_pct": 0, "trail_sell_pct": 100}
    floor_krw, step_idx, sell_pct, next_krw = sb.profit_guard_levels(entry, highest, guard)
    steps_out = [
        {"trigger_pct": float(s["trigger_pct"]), "floor_pct": float(s["floor_pct"]), "sell_pct": float(s.get("sell_pct", 100)), "done": bool(s.get("done", False))}
        for s in (guard.get("steps") or [])
    ]
    return {
        "plan_id": str(plan.plan_id),
        "account_id": str(plan.account_id),
        "account_alias": account.account_alias if account else str(plan.account_id),
        "auto_sell_enabled": bool(account and account.auto_sell_enabled),
        "orders_supported": bool(account and brokers.orders_blocked(account.broker) is None),
        "symbol": plan.symbol,
        "name": plan.name or plan.symbol,
        "state": plan.state,
        "held_qty": int(plan.held_qty),
        "avg_entry_krw": entry,
        "highest_krw": highest,
        "stop_pct": float(plan.stop_pct or 0),
        "profit_guard": {
            "steps": steps_out,
            "trail_activate_pct": float(guard.get("trail_activate_pct") or 0),
            "trail_pct": float(guard.get("trail_pct") or 0),
            "trail_sell_pct": float(guard.get("trail_sell_pct") or 100),
            "trail_done": bool(guard.get("trail_done", False)),
        },
        "active_floor_krw": round(floor_krw, 2) if floor_krw is not None else None,
        "active_sell_pct": sell_pct if step_idx is not None else None,
        "next_trigger_krw": round(next_krw, 2) if next_krw is not None else None,
        "updated_at": plan.watched_at or plan.created_at,
    }


def _open_guard(db: Session, account_id: int, symbol: str) -> TradePlan | None:
    return db.scalar(select(TradePlan).where(
        TradePlan.account_id == account_id, TradePlan.symbol == symbol,
        TradePlan.state.in_(executor.OPEN_STATES), TradePlan.profit_guard.is_not(None),
    ).order_by(TradePlan.plan_id.desc()).limit(1))


def _strategy_holding(db: Session, account_id: int, symbol: str) -> TradePlan | None:
    """The open plan of an assignment that holds the stock. A guard joins it: a second plan would count the same shares again."""
    return db.scalar(select(TradePlan).where(
        TradePlan.account_id == account_id, TradePlan.symbol == symbol, TradePlan.version_id.is_not(None),
        TradePlan.state.in_(executor.OPEN_STATES), TradePlan.held_qty > 0,
    ).order_by(TradePlan.plan_id.desc()).limit(1))


@router.get("/trading/guards", response_model=GuardList)
def list_guards(symbol: str | None = None, account_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    accounts = db.scalars(select(Account.account_id).where(Account.user_id == user.user_id)).all()
    if account_id:
        if not account_id.isdigit() or int(account_id) not in accounts:
            raise ApiError(404, "account_not_found", "account_id")
        accounts = [int(account_id)]
    q = select(TradePlan).where(
        TradePlan.account_id.in_(accounts or [0]),
        TradePlan.state.in_(executor.OPEN_STATES),
        TradePlan.profit_guard.is_not(None),
    )
    if symbol:
        q = q.where(TradePlan.symbol == symbol.strip())
    plans = db.scalars(q.order_by(TradePlan.account_id, TradePlan.symbol, TradePlan.plan_id.desc())).all()
    return {"guards": [_guard_record(db, p) for p in plans]}


@router.put("/trading/guards/{account_id}/{symbol}", response_model=GuardRecord)
def set_guard(account_id: str, symbol: str, body: GuardInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    code = symbol.strip()
    steps = sorted(body.steps, key=lambda s: s.trigger_pct)
    for idx, step in enumerate(steps):
        if step.floor_pct >= step.trigger_pct:
            raise ApiError(422, "invalid_guard_steps", "steps")
        if idx > 0 and step.trigger_pct <= steps[idx - 1].trigger_pct:
            raise ApiError(422, "invalid_guard_steps", "steps")
    if body.trail_activate_pct > 0 and body.trail_pct <= 0:
        raise ApiError(422, "invalid_guard_steps", "trail_pct")

    snapshot = sync.latest_snapshot(db, account.account_id)
    pos = next((p for p in (snapshot.positions if snapshot else []) if p.symbol == code and p.position_qty > 0), None)
    if not pos or not pos.avg_price_krw or pos.avg_price_krw <= 0:
        raise ApiError(404, "position_not_found", "symbol")

    guard_payload = {
        "steps": [
            {"trigger_pct": round(float(s.trigger_pct), 4), "floor_pct": round(float(s.floor_pct), 4), "sell_pct": round(float(s.sell_pct), 2), "done": False}
            for s in steps
        ],
        "trail_activate_pct": round(float(body.trail_activate_pct), 4),
        "trail_pct": round(float(body.trail_pct), 4),
        "trail_sell_pct": round(float(body.trail_sell_pct), 2),
        "trail_done": False,
    }
    entry_krw = Decimal(str(pos.avg_price_krw))
    cur_krw = Decimal(str(pos.price_krw)) if pos.price_krw and pos.price_krw > 0 else entry_krw
    qty = int(pos.position_qty)
    cost_krw = entry_krw * qty

    executor._lock(db, account.account_id)
    strategy = _strategy_holding(db, account.account_id, code)
    existing = _open_guard(db, account.account_id, code) or _live_stop_plan(db, account.account_id, code)
    if strategy and (existing is None or existing.plan_id == strategy.plan_id):
        # The guard is laid over the plan that bought the shares. Its quantity, price and own exits stay as they are;
        # a stop asked for here replaces the plan's stop, and the plan's stop comes back when the guard is removed.
        if strategy.state == "exiting" or db.scalar(select(OrderIntent.intent_id).where(OrderIntent.plan_id == strategy.plan_id, OrderIntent.purpose == "exit", OrderIntent.status.in_(executor.LIVE)).limit(1)):
            raise ApiError(409, "guard_exiting", "symbol")
        before_guard = strategy.profit_guard
        own_stop = (before_guard or {}).get("plan_stop_pct", str(strategy.stop_pct))
        guard_payload["plan_stop_pct"] = own_stop
        strategy.stop_pct = Decimal(str(body.stop_pct)) if body.stop_pct > 0 else Decimal(own_stop)
        strategy.profit_guard = guard_payload
        executor.event(db, strategy, "guard_updated" if before_guard else "guard_attached", steps=len(steps), stop_pct=float(strategy.stop_pct))
        audit.record(db, action="trading.guard_update" if before_guard else "trading.guard_create", outcome="succeeded", user_id=user.user_id, target_type="trade_plan",
                     target_id=str(strategy.plan_id), account_id=account.account_id, changes={"profit_guard": [before_guard, guard_payload]})
        db.commit()
        return _guard_record(db, strategy)
    if existing:
        if existing.state == "exiting" or db.scalar(select(OrderIntent.intent_id).where(OrderIntent.plan_id == existing.plan_id, OrderIntent.purpose == "exit", OrderIntent.status.in_(executor.LIVE)).limit(1)):
            raise ApiError(409, "guard_exiting", "symbol")
        before_guard = existing.profit_guard
        existing.held_qty = qty
        existing.avg_entry_krw = entry_krw
        existing.highest_krw = max(existing.highest_krw or entry_krw, cur_krw, entry_krw)
        existing.bought_krw = cost_krw
        existing.budget_krw = cost_krw
        existing.stop_pct = Decimal(str(body.stop_pct))
        existing.profit_guard = guard_payload
        executor.event(db, existing, "guard_updated", steps=len(steps), stop_pct=body.stop_pct)
        audit.record(db, action="trading.guard_update", outcome="succeeded", user_id=user.user_id, target_type="trade_plan",
                     target_id=str(existing.plan_id), account_id=account.account_id, changes={"profit_guard": [before_guard, guard_payload]})
        plan = existing
    else:
        plan = TradePlan(
            account_id=account.account_id,
            trade_date=executor.today(),
            symbol=code,
            name=pos.name or code,
            state="holding",
            budget_krw=cost_krw,
            stop_pct=Decimal(str(body.stop_pct)),
            trail_pct=Decimal("0"),
            hold_days=0,
            held_qty=qty,
            avg_entry_krw=entry_krw,
            highest_krw=max(cur_krw, entry_krw),
            bought_krw=cost_krw,
            profit_guard=guard_payload,
        )
        db.add(plan)
        db.flush()
        executor.event(db, plan, "created", by="profit_guard", qty=qty, avg_entry_krw=str(entry_krw))
        audit.record(db, action="trading.guard_create", outcome="succeeded", user_id=user.user_id, target_type="trade_plan",
                     target_id=str(plan.plan_id), account_id=account.account_id, changes={"symbol": [None, code], "profit_guard": [None, guard_payload]})
    db.commit()
    return _guard_record(db, plan)


@router.delete("/trading/guards/{account_id}/{symbol}", status_code=204)
def remove_guard(account_id: str, symbol: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    executor._lock(db, account.account_id)
    plan = _open_guard(db, account.account_id, symbol.strip())
    if not plan:
        raise ApiError(404, "guard_not_found", "symbol")
    if plan.state == "exiting" or db.scalar(select(OrderIntent.intent_id).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == "exit", OrderIntent.status.in_(executor.LIVE)).limit(1)):
        raise ApiError(409, "guard_exiting", "symbol")
    if plan.version_id:
        # A guard laid over a strategy's plan goes; the plan keeps its shares and gets its own stop back.
        plan.stop_pct = Decimal(str((plan.profit_guard or {}).get("plan_stop_pct", plan.stop_pct)))
        plan.profit_guard = null()
        executor.event(db, plan, "guard_removed")
    elif plan.close_stop:
        plan.profit_guard = null()
        plan.stop_pct = 0
    else:
        executor.close(db, plan, "manual")
    audit.record(db, action="trading.guard_delete", outcome="succeeded", user_id=user.user_id, target_type="trade_plan",
                 target_id=str(plan.plan_id), account_id=account.account_id, changes={"symbol": [plan.symbol, None]})
    db.commit()


class CloseStopInput(BaseModel):
    enabled: bool = Field(strict=True, description="이 계좌와 종목의 마감 손절 실주문을 사용한다")
    loss_pct: Decimal | None = Field(default=None, gt=0, lt=100, decimal_places=2, description="마감 평단 대비 하락률 (%)")
    sell_pct: int | None = Field(default=None, strict=True, ge=1, le=100, description="신호 수량 중 매도할 비율 (%)")


class CloseStopView(BaseModel):
    enabled: bool
    loss_pct: Decimal | None
    sell_pct: int | None
    auto_sell_enabled: bool
    connected: bool
    orders_supported: bool
    halted: bool
    signal_date: date | None
    target_qty: int | None
    order_status: str | None
    filled_qty: int


def _live_stop_plan(db, account_id, symbol):
    return db.scalar(select(TradePlan).where(TradePlan.account_id == account_id, TradePlan.symbol == symbol,
        TradePlan.state.in_(executor.OPEN_STATES), TradePlan.close_stop.is_not(None)))


def _close_stop_view(db, account, plan):
    rule = plan.close_stop if plan and plan.close_stop else {}
    attempts = []
    status = None
    if rule.get("signal_date"):
        attempts = db.scalars(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id,
            OrderIntent.reason == "close_stop", OrderIntent.created_at > datetime.fromisoformat(rule["snapshot_at"]))
            .order_by(OrderIntent.intent_id)).all()
        status = "pending" if rule.get("pending") else "skipped"
        if attempts and not rule.get("pending"):
            status = attempts[-1].status
    return CloseStopView(enabled=bool(rule), loss_pct=rule.get("loss_pct", settings().paper_stop_loss_pct), sell_pct=rule.get("sell_pct"),
        auto_sell_enabled=account.auto_sell_enabled, connected=account.connection_status == "connected",
        orders_supported=brokers.orders_blocked(account.broker) is None,
        halted=executor.control(db).halted, signal_date=rule.get("signal_date"), target_qty=rule.get("target_qty"),
        order_status=status,
        filled_qty=sum(a.applied_qty for a in attempts))


@router.get("/trading/close-stops/{account_id}/{symbol}", response_model=CloseStopView)
def get_close_stop(account_id: str, symbol: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    return _close_stop_view(db, account, _live_stop_plan(db, account.account_id, symbol))


@router.put("/trading/close-stops/{account_id}/{symbol}", response_model=CloseStopView)
def set_close_stop(account_id: str, symbol: str, body: CloseStopInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    executor._lock(db, account.account_id)
    plan = _live_stop_plan(db, account.account_id, symbol)
    before = plan.close_stop if plan else None
    if body.enabled:
        if account.environment != "real" or body.loss_pct is None or body.sell_pct is None:
            raise ApiError(422, "invalid_input")
        if before and Decimal(before["loss_pct"]) == body.loss_pct and before["sell_pct"] == body.sell_pct:
            return _close_stop_view(db, account, plan)
        snapshot = sync.latest_snapshot(db, account.account_id)
        pos = next((p for p in snapshot.positions if p.symbol == symbol and p.position_qty > 0), None) if snapshot else None
        if not pos or pos.avg_price_krw <= 0:
            raise ApiError(404, "position_not_found", "symbol")
        plans = db.scalars(select(TradePlan).where(TradePlan.account_id == account.account_id,
            TradePlan.symbol == symbol, TradePlan.state.in_(executor.OPEN_STATES))).all()
        if any(p is not plan and not p.profit_guard for p in plans) or len(plans) > 1:
            raise ApiError(409, "close_stop_conflict", "symbol")
        plan = plan or next(iter(plans), None)
        if not plan:
            cost = pos.avg_price_krw * pos.position_qty
            plan = TradePlan(account_id=account.account_id, trade_date=executor.today(), symbol=symbol, name=pos.name,
                            state="holding", budget_krw=cost, bought_krw=cost, held_qty=pos.position_qty,
                            avg_entry_krw=pos.avg_price_krw, highest_krw=max(pos.avg_price_krw, pos.price_krw),
                            stop_pct=0, trail_pct=0)
            db.add(plan)
            db.flush()
    if plan:
        active = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id,
            OrderIntent.purpose == "exit", OrderIntent.status.in_(executor.LIVE)))
        if active and (active.reason != "close_stop" or active.status not in executor.UNSENT):
            raise ApiError(409, "close_stop_exiting", "symbol")
        if active:
            active.status = "cancelled"
        if body.enabled:
            rule = {**(before or {}), "enabled_at": now().isoformat(), "loss_pct": str(body.loss_pct),
                    "sell_pct": body.sell_pct, "pending": False}
            plan.close_stop = rule
        else:
            plan.close_stop = None
            if not plan.profit_guard and not plan.version_id:
                executor.close(db, plan, "manual")
        audit.record(db, action="trading.close_stop", outcome="succeeded", user_id=user.user_id,
                     target_type="trade_plan", target_id=str(plan.plan_id), account_id=account.account_id,
                     changes={"close_stop": [before, plan.close_stop]})
        db.commit()
    return _close_stop_view(db, account, plan)
