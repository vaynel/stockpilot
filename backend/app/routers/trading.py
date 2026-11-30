"""The switches of automatic trading and what the plans are doing."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, brokers
from ..auth import current_user, now
from ..db import get_db
from ..errors import ApiError
from ..models import Account, AccountStop, AccountTradingSetting, TradePlan, User
from ..trading import executor
from .accounts import owned

router = APIRouter()


def account_body(db: Session, account: Account) -> dict:
    setting = db.get(AccountTradingSetting, account.account_id)
    stop = executor.open_stop(db, account.account_id)
    return {"account_id": str(account.account_id), "account_alias": account.account_alias, "broker": account.broker, "connection_status": account.connection_status,
            # Orders are written for KIS only so far.
            "orders_supported": hasattr(brokers.BROKERS[account.broker], "place_order"),
            "auto_enabled": bool(setting and setting.auto_enabled), "max_order_krw": setting.max_order_krw if setting else None,
            "daily_loss_limit_krw": setting.daily_loss_limit_krw if setting else None,
            "stop": {"stop_id": str(stop.stop_id), "stop_type": stop.stop_type, "reason": stop.reason, "occurred_at": stop.occurred_at} if stop else None}


def plan_body(plan: TradePlan) -> dict:
    return {"plan_id": str(plan.plan_id), "account_id": str(plan.account_id), "trade_date": plan.trade_date, "symbol": plan.symbol, "name": plan.name or plan.symbol,
            "state": plan.state, "close_reason": plan.close_reason, "held_qty": plan.held_qty, "avg_entry_krw": plan.avg_entry_krw, "bought_krw": plan.bought_krw, "sold_krw": plan.sold_krw,
            "stop_pct": plan.stop_pct, "trail_pct": plan.trail_pct, "exit_time": plan.exit_time, "created_at": plan.created_at, "closed_at": plan.closed_at,
            "orders": [{"intent_id": str(i.intent_id), "purpose": i.purpose, "side": i.side, "qty": i.qty, "limit_price_krw": i.limit_price_krw, "status": i.status,
                        "hold_reason": i.hold_reason, "reason": i.reason, "broker_order_no": i.broker_order_no, "filled_qty": i.applied_qty, "order_id": str(i.order_id) if i.order_id else None}
                       for i in plan.intents],
            "events": [{"at": e.at, "kind": e.kind, "detail": e.detail} for e in plan.events]}


@router.get("/trading")
def read_trading(day: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    control = executor.control(db)
    db.commit()
    accounts = db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)).all()
    plans = db.scalars(select(TradePlan).where(TradePlan.account_id.in_([a.account_id for a in accounts] or [0]), TradePlan.trade_date == (day or executor.today())).order_by(TradePlan.plan_id.desc())).all()
    return {"halted": control.halted, "reason": control.reason, "changed_at": control.changed_at, "watcher_seen_at": control.watcher_seen_at, "accounts": [account_body(db, a) for a in accounts], "plans": [plan_body(p) for p in plans]}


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


@router.put("/accounts/{account_id}/trading")
def set_account_trading(account_id: str, body: SettingInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    if body.auto_enabled and not hasattr(brokers.BROKERS[account.broker], "place_order"):
        raise ApiError(422, "broker_orders_unsupported", "auto_enabled")
    if body.auto_enabled and account.connection_status != "connected":
        raise ApiError(409, "account_disconnected", "account_id")
    setting = db.get(AccountTradingSetting, account.account_id)
    before = {"auto_enabled": bool(setting and setting.auto_enabled), "max_order_krw": str(setting.max_order_krw) if setting else None}
    if not setting:
        setting = AccountTradingSetting(account_id=account.account_id, max_order_krw=body.max_order_krw)
        db.add(setting)
    setting.auto_enabled, setting.max_order_krw, setting.daily_loss_limit_krw, setting.updated_at = body.auto_enabled, body.max_order_krw, body.daily_loss_limit_krw, now()
    audit.record(db, action="trading.account_on" if body.auto_enabled else "trading.account_off", outcome="succeeded", user_id=user.user_id, target_type="account",
                 target_id=str(account.account_id), account_id=account.account_id,
                 changes={"auto_enabled": [before["auto_enabled"], body.auto_enabled], "max_order_krw": [before["max_order_krw"], str(body.max_order_krw)]})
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
