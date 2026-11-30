"""Deposits and withdrawals of an account: what the broker listed, and rows the investor enters by hand."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, brokers
from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..models import CashFlow, User
from .accounts import owned

router = APIRouter()


def body(flow: CashFlow) -> dict:
    return {"flow_id": str(flow.flow_id), "flow_date": flow.flow_date, "direction": flow.direction, "category": flow.category, "amount_krw": flow.amount_krw, "remark": flow.remark,
            "source": flow.source}


@router.get("/accounts/{account_id}/cash-flows")
def list_flows(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The newest two hundred rows. `collected` says whether the broker lists them, so the screen knows who fills the list."""
    account = owned(db, user, account_id)
    rows = db.scalars(select(CashFlow).where(CashFlow.account_id == account.account_id).order_by(CashFlow.flow_date.desc(), CashFlow.flow_id.desc()).limit(200)).all()
    return {"collected": hasattr(brokers.BROKERS[account.broker], "cash_flows"), "cash_flows": [body(r) for r in rows]}


class FlowInput(BaseModel):
    flow_date: date
    direction: str
    amount_krw: Decimal = Field(gt=0, le=Decimal("100000000000"))
    remark: str = Field(default="", max_length=100)


@router.post("/accounts/{account_id}/cash-flows", status_code=201)
def add_flow(account_id: str, data: FlowInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A transfer entered by hand, for a broker that does not list them."""
    account = owned(db, user, account_id)
    if data.direction not in ("in", "out"):
        raise ApiError(422, "invalid_direction", "direction")
    if data.flow_date > now().astimezone(KST).date():
        raise ApiError(422, "invalid_date", "flow_date")
    flow = CashFlow(account_id=account.account_id, flow_date=data.flow_date, direction=data.direction, category="transfer", amount_krw=data.amount_krw, remark=data.remark.strip() or None, source="manual")
    db.add(flow)
    db.flush()
    audit.record(db, action="cash_flow.add", outcome="succeeded", user_id=user.user_id, target_type="cash_flow", target_id=str(flow.flow_id), account_id=account.account_id,
                 changes={"flow_date": [None, data.flow_date.isoformat()], "direction": [None, data.direction], "amount_krw": [None, str(data.amount_krw)]})
    db.commit()
    return body(flow)


@router.delete("/accounts/{account_id}/cash-flows/{flow_id}", status_code=204)
def remove_flow(account_id: str, flow_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Only a row entered by hand can be removed. A row from the broker would come back at the next reading."""
    account = owned(db, user, account_id)
    flow = db.get(CashFlow, int(flow_id)) if flow_id.isdigit() else None
    if not flow or flow.account_id != account.account_id:
        raise ApiError(404, "cash_flow_not_found", "flow_id")
    if flow.source != "manual":
        raise ApiError(409, "cash_flow_from_broker", "flow_id")
    audit.record(db, action="cash_flow.remove", outcome="succeeded", user_id=user.user_id, target_type="cash_flow", target_id=flow_id, account_id=account.account_id,
                 changes={"flow_date": [flow.flow_date.isoformat(), None], "direction": [flow.direction, None], "amount_krw": [str(flow.amount_krw), None]})
    db.delete(flow)
    db.commit()
