"""Talks to the broker for one account: verify a key, reuse or issue a token, and store a balance snapshot."""
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import brokers
from .auth import now
from .brokers import Balance, BrokerError, Position
from .brokers.base import KST, digits
from .models import Account, AccountDaily, AccountSnapshot, BrokerToken, PositionDaily, PositionSnapshot
from .security import decrypt_json, encrypt_json


def verify_key(broker: str, environment: str, app_key: str, app_secret: str, account_number: str) -> tuple[str, brokers.Token, Balance]:
    """Checks a key with read-only calls before anything is stored. Returns the account number the key really reaches."""
    api = brokers.client(broker, environment)
    token = api.issue_token(app_key, app_secret)
    wanted = digits(account_number)
    if broker == "kiwoom":
        found = api.account_numbers(token.value)
        if wanted:
            # Kiwoom shows ten digits where the last two classify the account, so the first eight identify it.
            match = next((n for n in found if n[:8] == wanted[:8]), None)
            if not match:
                raise BrokerError("account_mismatch", "the key belongs to another account")
            wanted = match
        else:
            wanted = found[0]
        balance = api.balance(token.value)
    else:
        balance = api.balance(token.value, wanted, app_key, app_secret)
    return wanted, token, balance


def _merge(positions: list[Position]) -> list[Position]:
    """One row per symbol. A broker can list a symbol twice, such as cash and credit holdings."""
    merged: dict[str, Position] = {}
    for p in positions:
        seen = merged.get(p.symbol)
        if not seen:
            merged[p.symbol] = p
            continue
        quantity = seen.position_qty + p.position_qty
        seen.avg_price_krw = (seen.avg_price_krw * seen.position_qty + p.avg_price_krw * p.position_qty) / Decimal(quantity)
        seen.position_qty = quantity
        seen.sellable_qty += p.sellable_qty
        seen.value_krw += p.value_krw
        seen.valuation_pnl_krw += p.valuation_pnl_krw
    return list(merged.values())


def store_snapshot(db: Session, account: Account, balance: Balance) -> AccountSnapshot:
    snapshot = AccountSnapshot(
        account_id=account.account_id, as_of=now(), cash_krw=balance.cash_krw, buying_power_krw=balance.buying_power_krw, equity_krw=balance.equity_krw,
        positions=[
            PositionSnapshot(symbol=p.symbol, name=p.name, position_qty=p.position_qty, sellable_qty=p.sellable_qty, avg_price_krw=p.avg_price_krw,
                             price_krw=p.price_krw, value_krw=p.value_krw, valuation_pnl_krw=p.valuation_pnl_krw)
            for p in _merge(balance.positions)
        ],
    )
    db.add(snapshot)
    db.flush()
    record_day(db, account, snapshot)
    account.connection_status = "connected"
    account.sync_status = "succeeded"
    account.sync_error = None
    account.last_sync_attempt_at = snapshot.as_of
    return snapshot


def record_day(db: Session, account: Account, snapshot: AccountSnapshot) -> None:
    """Keeps the newest balance of each Korean calendar day, so the last sync of a day is that day's closing state."""
    day = snapshot.as_of.astimezone(KST).date()
    statement = insert(AccountDaily).values(account_id=account.account_id, trade_date=day, equity_krw=snapshot.equity_krw, cash_krw=snapshot.cash_krw, as_of=snapshot.as_of)
    db.execute(statement.on_conflict_do_update(index_elements=["account_id", "trade_date"], set_={c: statement.excluded[c] for c in ("equity_krw", "cash_krw", "as_of")}))
    db.execute(delete(PositionDaily).where(PositionDaily.account_id == account.account_id, PositionDaily.trade_date == day))
    for p in snapshot.positions:
        db.add(PositionDaily(account_id=account.account_id, trade_date=day, symbol=p.symbol, name=p.name, position_qty=p.position_qty, avg_price_krw=p.avg_price_krw,
                             close_price_krw=p.price_krw, value_krw=p.value_krw, valuation_pnl_krw=p.valuation_pnl_krw))


def store_token(db: Session, account: Account, token: brokers.Token) -> None:
    db.merge(BrokerToken(account_id=account.account_id, token_ciphertext=encrypt_json({"token": token.value}), expires_at=token.expires_at))


def _token(db: Session, account: Account, secret: dict, api, fresh: bool = False) -> str:
    saved = db.get(BrokerToken, account.account_id)
    if saved and not fresh and saved.expires_at > now() + timedelta(minutes=10):
        return decrypt_json(saved.token_ciphertext)["token"]
    token = api.issue_token(secret["app_key"], secret["app_secret"])
    store_token(db, account, token)
    return token.value


def sync_account(db: Session, account: Account) -> AccountSnapshot | None:
    """Reads the balance from the broker and stores it. On failure the last snapshot stays and the failure is recorded."""
    if not account.credential:
        return None
    secret = decrypt_json(account.credential.secret_ciphertext)
    api = brokers.client(account.broker, account.environment)

    def read(fresh: bool) -> Balance:
        token = _token(db, account, secret, api, fresh)
        if account.broker == "kiwoom":
            return api.balance(token)
        return api.balance(token, secret["account_number"], secret["app_key"], secret["app_secret"])

    try:
        try:
            balance = read(fresh=False)
        except BrokerError as error:
            if error.code != "broker_auth_failed":
                raise
            # The saved token may have been revoked or replaced elsewhere. One new token, then give up.
            balance = read(fresh=True)
    except BrokerError as error:
        account.sync_status = "failed"
        account.sync_error = error.code
        account.last_sync_attempt_at = now()
        if error.code in ("broker_auth_failed", "account_mismatch"):
            account.connection_status = "check_failed"
        db.commit()
        raise
    snapshot = store_snapshot(db, account, balance)
    db.commit()
    return snapshot


def latest_snapshot(db: Session, account_id: int) -> AccountSnapshot | None:
    return db.scalar(select(AccountSnapshot).where(AccountSnapshot.account_id == account_id).order_by(AccountSnapshot.as_of.desc()).limit(1))
