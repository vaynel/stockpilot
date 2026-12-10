from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import audit, sync
from ..auth import current_user, now
from ..brokers import BrokerError
from ..brokers.base import digits
from ..db import get_db
from ..errors import ApiError
from ..models import Account, AccountCredential, AccountSnapshot, BrokerToken, User
from ..security import KEY_REF, account_key, encrypt_json, mask_tail

router = APIRouter()

BROKER_STATUS = {"broker_auth_failed": 422, "account_mismatch": 422, "broker_unavailable": 503, "broker_response_invalid": 502}
BROKER_FIELD = {"broker_auth_failed": "app_key", "account_mismatch": "account_number"}


def broker_error(error: BrokerError) -> ApiError:
    return ApiError(BROKER_STATUS.get(error.code, 502), error.code, BROKER_FIELD.get(error.code), error.retryable, error.detail or None)


class KeyInput(BaseModel):
    app_key: str = Field(min_length=1, max_length=512)
    app_secret: str = Field(min_length=1, max_length=512)


class NewAccount(KeyInput):
    broker: Literal["kiwoom", "kis"]
    environment: Literal["real", "paper"] = "real"
    account_alias: str = Field(min_length=1, max_length=30)
    # Required for kis. For kiwoom the key itself names the account, and a number given here is only checked against it.
    account_number: str = Field(default="", max_length=20)


def owned(db: Session, user: User, account_id: str) -> Account:
    account = db.get(Account, int(account_id)) if account_id.isdigit() else None
    # An account of another user is reported like a missing one, so its existence does not leak.
    if not account or account.user_id != user.user_id:
        raise ApiError(404, "account_not_found", "account_id")
    return account


def summary(account: Account, snapshot: AccountSnapshot | None) -> dict:
    return {
        "account_id": str(account.account_id),
        "account_alias": account.account_alias,
        "broker": account.broker,
        "environment": account.environment,
        "account_number_masked": account.account_number_masked,
        "masked_key": account.credential.masked_key if account.credential else None,
        "connection_status": account.connection_status,
        "verified_at": account.credential.verified_at if account.credential else None,
        "sync_status": account.sync_status,
        "sync_error": account.sync_error,
        "last_successful_sync_at": snapshot.as_of if snapshot else None,
        # Always false here. The real per-account switch is auto_enabled in GET /api/trading.
        "auto_enabled": False,
    }


def position(p) -> dict:
    return {"symbol": p.symbol, "name": p.name, "position_qty": p.position_qty, "sellable_qty": p.sellable_qty, "avg_price_krw": p.avg_price_krw,
            "price_krw": p.price_krw, "value_krw": p.value_krw, "valuation_pnl_krw": p.valuation_pnl_krw}


def detail(account: Account, snapshot: AccountSnapshot | None) -> dict:
    return {
        **summary(account, snapshot),
        "as_of": snapshot.as_of if snapshot else None,
        "cash_krw": snapshot.cash_krw if snapshot else None,
        "equity_krw": snapshot.equity_krw if snapshot else None,
        "buying_power_krw": snapshot.buying_power_krw if snapshot else None,
        "positions": [position(p) for p in snapshot.positions] if snapshot else [],
    }


@router.get("/accounts")
def list_accounts(user: User = Depends(current_user), db: Session = Depends(get_db)):
    accounts = db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)).all()
    return {"accounts": [summary(a, sync.latest_snapshot(db, a.account_id)) for a in accounts]}


@router.post("/accounts", status_code=201)
def add_account(body: NewAccount, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Adds a broker account. The key is tried with read-only calls first, and nothing is stored if that fails."""
    wanted = digits(body.account_number)
    if body.broker == "kis" and len(wanted) not in (8, 10):
        raise ApiError(422, "invalid_account_number", "account_number")
    if wanted and len(wanted) not in (8, 10):
        raise ApiError(422, "invalid_account_number", "account_number")
    try:
        number, token, balance = sync.verify_key(body.broker, body.environment, body.app_key.strip(), body.app_secret.strip(), wanted)
    except BrokerError as error:
        audit.record(db, action="account.connect", outcome="failed", user_id=user.user_id, target_type="account", reason_code=error.code)
        db.commit()
        raise broker_error(error) from None
    key = account_key(body.broker, body.environment, number[:8])
    # A disconnected account with the same number, such as one that arrived with imported history, is connected again
    # and keeps its history. A connected one is a duplicate.
    account = db.scalar(select(Account).where(Account.user_id == user.user_id, Account.broker == body.broker, Account.broker_account_key == key))
    if account and account.credential:
        raise ApiError(409, "account_already_connected", "account_number")
    if account:
        account.account_alias = body.account_alias.strip()
    else:
        account = Account(user_id=user.user_id, broker=body.broker, environment=body.environment, broker_account_key=key,
                          account_number_masked=mask_tail(number[:8]), account_alias=body.account_alias.strip(), connection_status="connected")
    account.credential = AccountCredential(
        secret_ciphertext=encrypt_json({"app_key": body.app_key.strip(), "app_secret": body.app_secret.strip(), "account_number": number}),
        key_ref=KEY_REF, masked_key=mask_tail(body.app_key.strip()), verified_at=now())
    db.add(account)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "account_already_connected", "account_number") from None
    sync.store_token(db, account, token)
    snapshot = sync.store_snapshot(db, account, balance)
    audit.record(db, action="account.connect", outcome="succeeded", user_id=user.user_id, account_id=account.account_id, target_type="account",
                 target_id=str(account.account_id), changes={"broker": body.broker, "environment": body.environment, "masked_key": account.credential.masked_key})
    db.commit()
    return detail(account, snapshot)


@router.get("/accounts/{account_id}")
def account_detail(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    return detail(account, sync.latest_snapshot(db, account.account_id))


@router.put("/accounts/{account_id}/credentials/current")
def replace_key(account_id: str, body: KeyInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Replaces the key of an account. The new key must reach the same account, or the old connection stays."""
    account = owned(db, user, account_id)
    try:
        if account.broker == "kiwoom":
            number, token, balance = sync.verify_key(account.broker, account.environment, body.app_key.strip(), body.app_secret.strip(), "")
        else:
            old = sync.decrypt_json(account.credential.secret_ciphertext)["account_number"] if account.credential else ""
            if not old:
                raise ApiError(409, "account_number_unknown", "account_id")
            number, token, balance = sync.verify_key(account.broker, account.environment, body.app_key.strip(), body.app_secret.strip(), old)
        if account_key(account.broker, account.environment, number[:8]) != account.broker_account_key:
            raise BrokerError("account_mismatch", "the key belongs to another account")
    except BrokerError as error:
        audit.record(db, action="account.replace_key", outcome="failed", user_id=user.user_id, account_id=account.account_id, target_type="account",
                     target_id=str(account.account_id), reason_code=error.code)
        db.commit()
        raise broker_error(error) from None
    before = account.credential.masked_key if account.credential else None
    account.credential = AccountCredential(
        secret_ciphertext=encrypt_json({"app_key": body.app_key.strip(), "app_secret": body.app_secret.strip(), "account_number": number}),
        key_ref=KEY_REF, masked_key=mask_tail(body.app_key.strip()), verified_at=now())
    db.flush()
    sync.store_token(db, account, token)
    snapshot = sync.store_snapshot(db, account, balance)
    audit.record(db, action="account.replace_key", outcome="succeeded", user_id=user.user_id, account_id=account.account_id, target_type="account",
                 target_id=str(account.account_id), changes={"masked_key": {"before": before, "after": account.credential.masked_key}})
    db.commit()
    return detail(account, snapshot)


def refresh(db: Session, account: Account) -> AccountSnapshot | None:
    if not account.credential:
        raise ApiError(409, "account_disconnected", "account_id")
    try:
        return sync.sync_account(db, account)
    except BrokerError as error:
        raise broker_error(error) from None


@router.post("/accounts/{account_id}/connection-checks")
def check_connection(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A read-only balance call with the stored key. It sends no order."""
    account = owned(db, user, account_id)
    snapshot = refresh(db, account)
    return {"connection_status": account.connection_status, "as_of": snapshot.as_of}


@router.post("/accounts/{account_id}/sync-runs")
def sync_now(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Reads the balance again. It runs inside the request for now, so the answer is already the result."""
    account = owned(db, user, account_id)
    return detail(account, refresh(db, account))


@router.delete("/accounts/{account_id}/credentials/current")
def disconnect(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, account_id)
    account.credential = None
    token = db.get(BrokerToken, account.account_id)
    if token:
        db.delete(token)
    account.connection_status = "disconnected"
    audit.record(db, action="account.disconnect", outcome="succeeded", user_id=user.user_id, account_id=account.account_id, target_type="account", target_id=str(account.account_id))
    db.commit()
    return {"connection_status": "disconnected", "needs_reconciliation": False}


@router.delete("/accounts/{account_id}", status_code=204)
def remove_account(account_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Removes an account and its snapshots. Only a disconnected account can be removed."""
    account = owned(db, user, account_id)
    if account.credential:
        raise ApiError(409, "account_still_connected", "account_id")
    audit.record(db, action="account.remove", outcome="succeeded", user_id=user.user_id, account_id=account.account_id, target_type="account", target_id=str(account.account_id))
    db.delete(account)
    db.commit()


@router.get("/portfolio")
def portfolio(account_ids: list[str] = Query(default=[]), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Holdings of the chosen accounts added up by symbol. With no account_ids, every account of the user."""
    if account_ids:
        accounts = [owned(db, user, account_id) for account_id in account_ids]
    else:
        accounts = db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)).all()
    parts = [(a, sync.latest_snapshot(db, a.account_id)) for a in accounts]
    known = [(a, s) for a, s in parts if s]
    merged: dict[str, dict] = {}
    for account, snapshot in known:
        for p in snapshot.positions:
            row = merged.setdefault(p.symbol, {"symbol": p.symbol, "name": p.name, "position_qty": 0, "sellable_qty": 0, "cost_krw": Decimal(0), "price_krw": p.price_krw,
                                               "value_krw": Decimal(0), "valuation_pnl_krw": Decimal(0), "lots": []})
            row["position_qty"] += p.position_qty
            row["sellable_qty"] += p.sellable_qty
            row["cost_krw"] += p.avg_price_krw * p.position_qty
            row["value_krw"] += p.value_krw
            row["valuation_pnl_krw"] += p.valuation_pnl_krw
            row["lots"].append({"account_id": str(account.account_id), **position(p)})
    positions = sorted(merged.values(), key=lambda r: r["value_krw"], reverse=True)
    states = sync.stock_states(db, [row["symbol"] for row in positions])
    for row in positions:
        row["avg_price_krw"] = row["cost_krw"] / row["position_qty"]
        row.update(states[row["symbol"]])
    powers = [s.buying_power_krw for _, s in known]
    return {
        # The oldest snapshot among the accounts: the total is only as fresh as its stalest part.
        "as_of": min((s.as_of for _, s in known), default=None),
        "cash_krw": sum((s.cash_krw for _, s in known), Decimal(0)) if known else None,
        "equity_krw": sum((s.equity_krw for _, s in known), Decimal(0)) if known else None,
        "buying_power_krw": sum(powers, Decimal(0)) if powers and all(p is not None for p in powers) else None,
        "positions": positions,
        "accounts": [detail(a, s) for a, s in parts],
    }
