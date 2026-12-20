"""Themes of the day: how each of the broker's themes moved, read three times a day and kept raw.

    ./run.sh python -m app.market.themes           # reads the slot that is due now, if any
    ./run.sh python -m app.market.themes --close   # reads now as the close of today

The leading themes of a day are the ones money rushed to in the first half hour, against each theme's usual first half
hour (app/market/open_money.py). The 09:30 reading keeps each stock's half hour for that rule. A quiet day has fewer
than three, or none. They are picked when the rows are read back, so the rule can change without collecting anything again.
"""
import argparse
import logging
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import brokers, sync
from ..auth import now
from ..config import settings
from ..brokers import BrokerError
from ..brokers.base import KST
from ..db import session_factory
from ..models import Account, MarketDay, OpenTurnover, ThemeDay, ThemeStock, ThemeStockDay
from ..security import decrypt_json
from . import open_money

log = logging.getLogger(__name__)
# 0930 is read from 09:30 and 1100 from 11:00, each for a quarter of an hour. close is read any time after the market has closed.
# 1100 is a second look at where the money of the morning went: the turnover and change so far, for research on a later pick.
EARLY = ("09:30", "09:45")
LATE_MORNING = ("11:00", "11:15")
CLOSE_FROM = "15:45"
# The reading that decides the leading themes of a day: the first half hour.
LEADING_SLOT = "0930"
LATE_SLOT = "1100"


def _latest(rows: list[dict], key: str) -> list[dict]:
    return list({row[key]: row for row in rows}.values())


def read(db: Session) -> list[dict]:
    """Every theme from Kiwoom, ranked by the change of the day. Empty without a connected Kiwoom account."""
    account = db.scalar(select(Account).where(Account.broker == "kiwoom", Account.connection_status == "connected").order_by(Account.account_id))
    if not account or not account.credential:
        return []
    secret = decrypt_json(account.credential.secret_ciphertext)
    api = brokers.client("kiwoom", account.environment)
    token = sync._token(db, account, secret, api)
    rows = _latest(api.themes(token), "theme_code")
    for row in rows:
        # One call a theme. A theme whose call fails keeps no turnover and can not lead that day, and its stored stocks stay as they were.
        try:
            row["members"] = _latest(api.theme_stocks(token, row["theme_code"]), "symbol")
            # What has been traded today in the theme's stocks: the price now times the volume so far, summed.
            row["turnover_krw"] = sum(m["price_krw"] * m["volume"] for m in row["members"])
        except BrokerError:
            row["members"], row["turnover_krw"] = None, None
    return rows


def store_members(db: Session, day: date, rows: list[dict]) -> int:
    """Which stocks each theme holds, as the broker listed them in this reading. A stock the broker took out of a theme goes."""
    count = 0
    for row in rows:
        members = {m["symbol"]: m["name"] for m in row.get("members") or []}
        if not members:
            continue  # the call failed or the theme came back empty: what is stored is the best there is
        db.execute(delete(ThemeStock).where(ThemeStock.theme_code == row["theme_code"], ThemeStock.symbol.not_in(list(members))))
        statement = insert(ThemeStock).values([{"theme_code": row["theme_code"], "symbol": symbol, "theme_name": row["name"], "name": name, "seen_on": day} for symbol, name in members.items()])
        db.execute(statement.on_conflict_do_update(index_elements=["theme_code", "symbol"], set_={c: statement.excluded[c] for c in ("theme_name", "name", "seen_on")}))
        count += len(members)
    return count


def store_member_days(db: Session, day: date, slot: str, rows: list[dict]) -> int:
    """The stocks of each theme as this reading listed them, kept apart for each day and slot.

    Reading the same slot again replaces the theme's list for that slot, so two readings never mix into a list the broker
    never gave. A theme whose call failed or came back empty keeps what an earlier reading of the slot stored, or nothing."""
    listed = {row["theme_code"]: sorted({m["symbol"] for m in row["members"]}) for row in rows if row.get("members")}
    if not listed:
        return 0
    codes = sorted(listed)
    # A manual --close and the timed reading can run at once: one slot of a day is replaced by one of them at a time.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"theme_stock_days:{day.isoformat()}:{slot}"})
    for start in range(0, len(codes), 1000):
        db.execute(delete(ThemeStockDay).where(ThemeStockDay.trade_date == day, ThemeStockDay.slot == slot, ThemeStockDay.theme_code.in_(codes[start:start + 1000])))
    values = [{"trade_date": day, "slot": slot, "theme_code": code, "symbol": symbol} for code in codes for symbol in listed[code]]
    # Four values a row: a thousand rows stay far under the 65,535 parameters PostgreSQL takes in one statement.
    for start in range(0, len(values), 1000):
        db.execute(insert(ThemeStockDay).values(values[start:start + 1000]).on_conflict_do_nothing(index_elements=["trade_date", "slot", "theme_code", "symbol"]))
    return len(values)


def themes_of(db: Session, symbols: list[str]) -> dict[str, dict]:
    """The themes that hold any of the stocks: theme code to its name and which of the stocks are in it."""
    found: dict[str, dict] = {}
    for row in db.scalars(select(ThemeStock).where(ThemeStock.symbol.in_(symbols or [""])).order_by(ThemeStock.theme_code, ThemeStock.symbol)):
        found.setdefault(row.theme_code, {"name": row.theme_name, "symbols": []})["symbols"].append(row.symbol)
    return found


def members_as_of(db: Session) -> date | None:
    """The day of the newest reading of which stocks the themes hold. None before the first one."""
    return db.scalar(select(func.max(ThemeStock.seen_on)))


def stock_leader(members: list[dict]) -> dict:
    # The broker returns price and cumulative volume. Use the same turnover estimate as the theme total.
    winner = min(members, key=lambda m: (-m["price_krw"] * m["volume"], m["symbol"]), default=None)
    amount = winner["price_krw"] * winner["volume"] if winner else 0
    return {"leader_symbol": winner["symbol"] if amount else None, "leader_name": winner["name"] if amount else None,
            "leader_turnover_krw": amount or None, "leader_change_pct": winner.get("change_pct") if amount else None}


def store(db: Session, day: date, slot: str, rows: list[dict], source: str = "kiwoom", *, read_at: datetime | None = None) -> int:
    if rows:
        rows = _latest(rows, "theme_code")
        # The 1100 reading is for research. The leading themes of the day read the newest members, so a list that moved
        # at 11:00 would change a pick made at 09:30: theme_stocks is left to the 0930 and close readings.
        if slot != LATE_SLOT:
            try:  # which stocks the themes hold is an extra: the readings of the day are stored whether or not it can be
                with db.begin_nested():
                    store_members(db, day, rows)
            except Exception as error:  # noqa: BLE001
                log.warning("theme members failed %s sqlstate=%s", type(error).__name__, getattr(getattr(error, "orig", None), "sqlstate", None))
        try:  # the members of the day are for research: a failure here keeps the readings and the newest members
            with db.begin_nested():
                store_member_days(db, day, slot, rows)
        except Exception as error:  # noqa: BLE001
            log.warning("theme member days failed %s sqlstate=%s", type(error).__name__, getattr(getattr(error, "orig", None), "sqlstate", None))
        rows = [{**{name: value for name, value in row.items() if name != "members"},
                 **stock_leader(row.get("members") or [])} for row in rows]
        statement = insert(ThemeDay).values([{"trade_date": day, "slot": slot, "source": source, "read_at": read_at, **row} for row in rows])
        db.execute(statement.on_conflict_do_update(index_elements=["trade_date", "slot", "theme_code"], set_={
            c: statement.excluded[c] for c in ("name", "stock_count", "rising_count", "falling_count", "change_pct", "period_return_pct", "main_stocks", "turnover_krw", "source", "read_at",
                                               "leader_symbol", "leader_name", "leader_turnover_krw", "leader_change_pct")}))
        db.commit()
    return len(rows)


def due_slot(db: Session, moment: datetime) -> str | None:
    local = moment.astimezone(KST)
    clock = local.strftime("%H:%M")
    known = db.get(MarketDay, local.date())
    if local.weekday() >= 5 or (known and not known.is_open):
        return None
    slot = ("0930" if EARLY[0] <= clock < EARLY[1] else LATE_SLOT if LATE_MORNING[0] <= clock < LATE_MORNING[1]
            else "close" if clock >= CLOSE_FROM else None)
    if slot and db.scalar(select(func.count()).select_from(ThemeDay).where(ThemeDay.trade_date == local.date(), ThemeDay.slot == slot)):
        return None
    return slot


def collect_due(db: Session, moment: datetime) -> int:
    slot = due_slot(db, moment)
    if not slot:
        return 0
    day, rows = moment.astimezone(KST).date(), read(db)
    if slot == LEADING_SLOT:
        open_money.from_reading(db, day, rows)
    return store(db, day, slot, rows, read_at=now())


def recommendations(db: Session, today: date) -> dict:
    """The stock of each leading theme of the newest day that has the half hours: the one that drew the most money among those above their usual."""
    day = db.scalar(select(func.max(OpenTurnover.trade_date)).where(OpenTurnover.trade_date <= today))
    picks = open_money.surges(db, day) if day else []
    stocks = []
    for theme in picks:
        stock = max(theme["surged"], key=lambda s: (s["turnover_krw"], s["symbol"]))
        stocks.append({"theme_code": theme["theme_code"], "theme_name": theme["name"], "symbol": stock["symbol"], "name": stock["name"],
                       "turnover_krw": stock["turnover_krw"], "change_pct": stock["change_pct"]})
    read_at = db.scalar(select(func.max(OpenTurnover.read_at)).where(OpenTurnover.trade_date == day)) if day else None
    return {"date": day, "read_at": read_at, "ready": day is not None, "stocks": stocks}


def leading_by_day(db: Session, start: date, end: date, top: int = 3) -> dict[date, list[dict]]:
    """The leading themes of each day in the range that has the half hours of its stocks."""
    days = db.scalars(select(OpenTurnover.trade_date).where(OpenTurnover.trade_date >= start, OpenTurnover.trade_date <= end).distinct().order_by(OpenTurnover.trade_date))
    return {day: open_money.surges(db, day, top) for day in days}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--close", action="store_true", help="read now as the close of today")
    forced = parser.parse_args().close
    with session_factory()() as db:
        moment = now()
        print("themes", store(db, moment.astimezone(KST).date(), "close", read(db), read_at=now()) if forced else collect_due(db, moment))


if __name__ == "__main__":
    main()
