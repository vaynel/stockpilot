"""Talks to the broker for one account: verify a key, reuse or issue a token, and store a balance snapshot."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import brokers
from .auth import now
from .brokers import Balance, BrokerError, Position
from .brokers.base import KST, digits
from .models import Account, AccountDaily, AccountSnapshot, BrokerToken, Fill, Order, PositionDaily, PositionSnapshot, RealizedMatch, Stock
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
    api = brokers.client(account.broker, account.environment, account_id=account.account_id)

    if hasattr(api, "use"):
        api.use(secret)

    def read(fresh: bool) -> Balance:
        return api.balance(_token(db, account, secret, api, fresh))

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
    try:
        sync_history(db, account, api, _token(db, account, secret, api))
        db.commit()
    except BrokerError:
        # The balance and the orders read so far are already stored. The rest is read again at the next sync.
        db.rollback()
    try:
        sync_stocks(db, api, _token(db, account, secret, api))
        db.commit()
    except BrokerError:
        db.rollback()
    return snapshot


STOCKS_EVERY = timedelta(hours=6)
# A market list shorter than this is taken as a broken answer, so that it cannot mark every stock as delisted.
STOCK_LIST_MIN = 1000


def sync_stocks(db: Session, api, token: str) -> dict[str, int]:
    """Reads the trading state of every listed stock. A stock seen in an earlier list and missing now is marked delisted."""
    if not hasattr(api, "stock_list"):
        return {}
    started = now()
    last = db.scalar(select(func.max(Stock.status_checked_at)))
    if last and last > started - STOCKS_EVERY:
        return {}
    listed = api.stock_list(token)
    if any(sum(s.market == market for s in listed) < STOCK_LIST_MIN for market in ("KOSPI", "KOSDAQ")):
        raise BrokerError("broker_response_invalid", "ka10099 returned a short list")
    rows = {s.symbol: {"symbol": s.symbol, "name": s.name, "market": s.market, "trading_status": "halted" if s.halted else "normal", "is_trading": not s.halted,
                       "is_managed": s.managed, "caution": s.caution, "status_checked_at": started, "updated_at": started} for s in listed}
    statement = insert(Stock).values(list(rows.values()))
    db.execute(statement.on_conflict_do_update(index_elements=["symbol"], set_={c: statement.excluded[c] for c in next(iter(rows.values())) if c != "symbol"}))
    gone = db.execute(update(Stock).where(Stock.status_checked_at < started, Stock.trading_status != "delisted")
                      .values(trading_status="delisted", is_trading=False, updated_at=started)).rowcount
    return {"listed": len(rows), "halted": sum(r["trading_status"] == "halted" for r in rows.values()), "delisted": gone}


HISTORY_DAYS = 14


def sync_history(db: Session, account: Account, api, token: str) -> dict[str, int]:
    """Reads recent orders and realized profit from the broker. Orders already known, such as imported ones, are updated in place."""
    if not hasattr(api, "orders"):
        return {}
    today = now().astimezone(KST).date()
    known = db.scalar(select(func.max(Order.broker_order_date)).where(Order.account_id == account.account_id))
    first = max(known or today - timedelta(days=HISTORY_DAYS), today - timedelta(days=HISTORY_DAYS))
    count = {"orders": 0, "fills": 0, "realized": 0}
    day = first
    while day <= today:
        if day.weekday() < 5:
            for o in api.orders(token, day):
                store_order(db, account, o, today)
                count["orders"] += 1
                count["fills"] += o.filled_qty > 0
        day += timedelta(days=1)
    # The fills are stored before anything else is asked: a later call that fails must not take them back.
    db.commit()
    # Profit already imported from MyFin stays as it is. The broker's figures start on the day after the last imported sale.
    imported = db.scalar(select(func.max(RealizedMatch.exit_at)).where(RealizedMatch.account_id == account.account_id, RealizedMatch.import_key.like("myfin:%")))
    start = max(imported.astimezone(KST).date() + timedelta(days=1) if imported else date.min, today - timedelta(days=HISTORY_DAYS))
    prefix = f"{account.broker}:realized:{account.account_id}:"
    rows = api.realized(token, start, today)
    db.execute(delete(RealizedMatch).where(RealizedMatch.account_id == account.account_id, RealizedMatch.import_key.like(prefix + "%"),
                                           RealizedMatch.exit_at >= datetime.combine(start, time(), KST)))
    seen: dict[date, int] = {}
    for r in rows:
        seen[r.day] = seen.get(r.day, 0) + 1
        fee_tax = r.fee_krw + r.tax_krw
        db.add(RealizedMatch(account_id=account.account_id, symbol=r.symbol, entry_source="unknown", exit_source="unknown", method="unknown",
                             # The broker gives the day of the sale, not its time. The close of that day stands for it.
                             exit_at=datetime.combine(r.day, time(15, 30), KST), entry_price_krw=r.buy_price_krw, exit_price_krw=r.sell_price_krw, qty=r.qty,
                             gross_pnl_krw=r.net_pnl_krw + fee_tax, net_pnl_krw=r.net_pnl_krw, return_pct=r.return_pct, fee_krw=r.fee_krw, tax_krw=r.tax_krw,
                             import_key=f"{prefix}{r.day.isoformat()}:{seen[r.day]}"))
        count["realized"] += 1
    return count


def store_order(db: Session, account: Account, o, today: date) -> None:
    if o.cancelled and o.filled_qty == 0:
        status = "cancelled"
    elif o.filled_qty >= o.order_qty > 0:
        status = "filled"
    elif o.filled_qty > 0:
        status = "partially_filled"
    else:
        status = "accepted" if o.order_date == today else "expired"
    order = db.scalar(select(Order).where(Order.account_id == account.account_id, Order.broker_order_date == o.order_date,
                                         Order.broker_order_no == o.order_no).with_for_update().execution_options(populate_existing=True))
    # A delayed poll must not undo a fill or reopen a terminal order from the faster poll.
    if order and (order.filled_qty > o.filled_qty or
                  (order.filled_qty == o.filled_qty and order.status in ("filled", "cancelled", "expired") and status == "accepted")):
        return
    if not order:
        # A program reaches the broker through its REST API. Everything else is the investor in the broker's own apps.
        order = Order(account_id=account.account_id, broker_order_date=o.order_date, broker_order_no=o.order_no, origin="broker", source="auto" if o.channel == "REST API" else "personal")
        db.add(order)
    order.symbol, order.name, order.side, order.channel, order.status = o.symbol, o.name, o.side, o.channel, status
    order.ordered_at, order.order_price_krw, order.order_qty, order.filled_qty = o.ordered_at, o.order_price_krw, o.order_qty, o.filled_qty
    order.avg_fill_price_krw = o.fill_price_krw if o.filled_qty else None
    order.filled_at = order.filled_at or (o.ordered_at if o.filled_qty else None)
    order.broker_raw = o.raw
    db.flush()
    fill = db.scalar(select(Fill).where(Fill.order_id == order.order_id, Fill.granularity == "order_total"))
    if not o.filled_qty:
        return
    if not fill:
        fill = Fill(account_id=account.account_id, order_id=order.order_id, fill_key=f"{account.broker}:{o.order_date:%Y%m%d}:{o.order_no}:total", granularity="order_total", executed_at=o.ordered_at)
        db.add(fill)
    fill.symbol, fill.name, fill.side, fill.source = o.symbol, o.name, o.side, order.source
    fill.qty, fill.price_krw, fill.amount_krw = o.filled_qty, o.fill_price_krw, o.fill_price_krw * o.filled_qty


def latest_snapshot(db: Session, account_id: int) -> AccountSnapshot | None:
    return db.scalar(select(AccountSnapshot).where(AccountSnapshot.account_id == account_id).order_by(AccountSnapshot.as_of.desc()).limit(1))


def stock_states(db: Session, symbols: list[str]) -> dict[str, dict]:
    """Trading state per symbol for the screens. A stock never seen in the broker's list reads as normal."""
    found = {s.symbol: s for s in db.scalars(select(Stock).where(Stock.symbol.in_(symbols or [""])))}
    return {symbol: {"trading_status": found[symbol].trading_status if symbol in found else "normal", "is_managed": bool(symbol in found and found[symbol].is_managed),
                     "caution": found[symbol].caution if symbol in found else None} for symbol in symbols}
