"""The numbers the whole market is read by: indices, the exchange rate, bond yields, the night futures, and who bought.

Read through a connected Korea Investment account and kept by day. Nothing here belongs to an investor.

    ./run.sh python -m app.market.series   # reads the last three weeks now
"""
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import brokers, sync
from ..auth import now
from ..brokers import BrokerError
from ..brokers.base import KST
from ..db import session_factory
from ..models import Account, MarketInvestorDay, MarketQuote
from ..security import decrypt_json

# series: (how it is read, the broker's code, the name a report shows)
INDICES = {"kospi": ("0001", "코스피"), "kosdaq": ("1001", "코스닥")}
WORLD = {"nasdaq": ("N", "COMP", "나스닥"), "sox": ("N", "SOX", "필라델피아 반도체"), "spx": ("N", "SPX", "S&P500"),
         "usdkrw": ("X", "FX@KRW", "원/달러"), "us10y": ("I", "Y0202", "미 10년 금리"), "kr3y": ("I", "Y0101", "국고 3년")}
NIGHT = "night_futures"
NAMES = {**{k: v[1] for k, v in INDICES.items()}, **{k: v[2] for k, v in WORLD.items()}, NIGHT: "야간선물"}


def reader(db: Session):
    """A connected Korea Investment account to read with: (client, token). None when there is none."""
    for account in db.scalars(select(Account).where(Account.broker == "kis").order_by(Account.account_id)):
        if not account.credential:
            continue
        api = brokers.client(account.broker, account.environment)
        secret = decrypt_json(account.credential.secret_ciphertext)
        api.use(secret)
        try:
            return api, sync._token(db, account, secret, api)
        except BrokerError:
            db.rollback()
    return None


def _keep(db: Session, series: str, rows: list[tuple[date, float]], change: float | None = None) -> int:
    for day, close in rows:
        statement = insert(MarketQuote).values(series=series, trade_date=day, close=close, change_pct=change)
        db.execute(statement.on_conflict_do_update(index_elements=["series", "trade_date"], set_={"close": close, "change_pct": change, "read_at": now()}))
    return len(rows)


def refresh(db: Session, start: date, end: date) -> dict[str, int]:
    """Reads every series for the range and stores it. A series that fails is left as it was: the answer says how many days each one stored."""
    found = reader(db)
    if not found:
        return {}
    api, token = found
    stored: dict[str, int] = {}

    def attempt(name: str, read) -> None:
        try:
            stored[name] = read()
            db.commit()
        except (BrokerError, ValueError, KeyError):
            db.rollback()
            stored[name] = 0

    for series, (code, _) in INDICES.items():
        attempt(series, lambda code=code, series=series: _keep(db, series, api.index_days(token, code, start, end)))
    for series, (kind, code, _) in WORLD.items():
        attempt(series, lambda kind=kind, code=code, series=series: _keep(db, series, api.world_days(token, kind, code, start, end)))

    def night() -> int:
        last = api.night_futures(token)
        return _keep(db, NIGHT, [(last["date"], last["close"])], last["change_pct"]) if last else 0

    attempt(NIGHT, night)

    def investors(market: str, code: str) -> int:
        rows = [r for r in api.market_investors(token, code, end) if start <= r["trade_date"] <= end]
        for r in rows:
            values = {"foreign_mkrw": r["foreign_mkrw"], "institution_mkrw": r["institution_mkrw"], "individual_mkrw": r["individual_mkrw"]}
            db.execute(insert(MarketInvestorDay).values(market=market, trade_date=r["trade_date"], **values).on_conflict_do_update(index_elements=["market", "trade_date"], set_=values))
        return len(rows)

    for market, (code, _) in INDICES.items():
        attempt("investors_" + market, lambda market=market, code=code: investors(market, code))
    return stored


def refresh_index(db: Session, name: str, start: date, end: date) -> int:
    """Stores a Korean index for a long range. The broker answers about fifty days a call, so the range is read in pieces."""
    found = reader(db)
    if not found:
        return 0
    api, token = found
    stored, since = 0, start
    while since <= end:
        until = min(since + timedelta(days=59), end)
        try:
            stored += _keep(db, name, api.index_days(token, INDICES[name][0], since, until))
            db.commit()
        except (BrokerError, ValueError, KeyError):
            db.rollback()
        since = until + timedelta(days=1)
    return stored


def collect_due(db: Session, moment) -> dict[str, int]:
    """Reads once in the morning, after the night session and the US close, and once after the Korean close.

    The broker answers only the newest night session, so a morning that is skipped loses that night.
    """
    local = moment.astimezone(KST)
    clock = local.strftime("%H:%M")
    if not ("07:30" <= clock < "09:00" or "16:00" <= clock < "17:30"):
        return {}
    last = db.scalar(select(MarketQuote.read_at).order_by(MarketQuote.read_at.desc()).limit(1))
    if last and moment - last < timedelta(hours=3):
        return {}
    return refresh(db, local.date() - timedelta(days=7), local.date())


def closes(db: Session, series: str, start: date, end: date) -> list[tuple[date, float]]:
    rows = db.execute(select(MarketQuote.trade_date, MarketQuote.close).where(MarketQuote.series == series, MarketQuote.trade_date >= start, MarketQuote.trade_date <= end).order_by(MarketQuote.trade_date)).all()
    return [(d, float(c)) for d, c in rows]


def main() -> None:
    today = now().astimezone(KST).date()
    with session_factory()() as db:
        print("market series", refresh(db, today - timedelta(days=21), today))


if __name__ == "__main__":
    main()
