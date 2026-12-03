"""Themes of the day: how each of the broker's themes moved, read twice a day and kept raw.

    ./run.sh python -m app.market.themes           # reads the slot that is due now, if any
    ./run.sh python -m app.market.themes --close   # reads now as the close of today

The leading themes of a day are the three with the most money traded in their stocks between the open and 09:30
(`leading`), counted in won as it is: the money goes where it goes. A theme under the least amount
(`LEADING_THEME_MIN_KRW`) does not lead, so a quiet day has fewer than three, or none. They are picked when the rows
are read back, so the rule can change without collecting anything again.
"""
import argparse
import logging
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import brokers, sync
from ..auth import now
from ..config import settings
from ..brokers import BrokerError
from ..brokers.base import KST
from ..db import session_factory
from ..models import Account, MarketDay, ThemeDay, ThemeStock
from ..security import decrypt_json

log = logging.getLogger(__name__)
# 0930 is read from 09:30 for a quarter of an hour. close is read any time after the market has closed.
EARLY = ("09:30", "09:45")
CLOSE_FROM = "15:45"
# The reading that decides the leading themes of a day: the first half hour.
LEADING_SLOT = "0930"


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
        try:  # which stocks the themes hold is an extra: the readings of the day are stored whether or not it can be
            with db.begin_nested():
                store_members(db, day, rows)
        except Exception as error:  # noqa: BLE001
            log.warning("theme members failed %s sqlstate=%s", type(error).__name__, getattr(getattr(error, "orig", None), "sqlstate", None))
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
    slot = "0930" if EARLY[0] <= clock < EARLY[1] else "close" if clock >= CLOSE_FROM else None
    if slot and db.scalar(select(func.count()).select_from(ThemeDay).where(ThemeDay.trade_date == local.date(), ThemeDay.slot == slot)):
        return None
    return slot


def collect_due(db: Session, moment: datetime) -> int:
    slot = due_slot(db, moment)
    if not slot:
        return 0
    return store(db, moment.astimezone(KST).date(), slot, read(db), read_at=now())


def _ranked(rows: list[ThemeDay], top: int) -> list[ThemeDay]:
    """The themes with the most money traded in the first half hour, most first. `rows` are the 0930 readings of one day.

    A theme that traded less than the least amount is left out, so the list can be shorter than `top` or empty.
    """
    least = settings().leading_theme_min_krw
    known = [r for r in rows if r.turnover_krw is not None and r.turnover_krw > 0 and r.turnover_krw >= least]
    return sorted(known, key=lambda r: (-r.turnover_krw, r.theme_code))[:top]


def recommendations(db: Session, today: date) -> dict:
    day = db.scalar(select(func.max(ThemeDay.trade_date)).where(ThemeDay.slot == LEADING_SLOT, ThemeDay.trade_date <= today))
    rows = db.scalars(select(ThemeDay).where(ThemeDay.trade_date == day, ThemeDay.slot == LEADING_SLOT)).all() if day else []
    ranked = _ranked(rows, 3)
    stocks = [{"theme_code": r.theme_code, "theme_name": r.name, "symbol": r.leader_symbol, "name": r.leader_name,
               "turnover_krw": r.leader_turnover_krw, "change_pct": r.leader_change_pct} for r in ranked if r.leader_symbol]
    return {"date": day, "read_at": max((r.read_at for r in rows if r.read_at), default=None),
            "ready": bool(rows) and all(r.turnover_krw is not None for r in rows) and len(stocks) == len(ranked), "stocks": stocks}


def leading(rows: list[ThemeDay], top: int = 3) -> list[dict]:
    return [{"theme_code": r.theme_code, "name": r.name, "turnover_krw": r.turnover_krw, "change_pct": r.change_pct, "stock_count": r.stock_count, "rising_count": r.rising_count,
             "main_stocks": r.main_stocks} for r in _ranked(rows, top)]


def leading_by_day(db: Session, start: date, end: date, top: int = 3) -> dict[date, list[dict]]:
    """The leading themes of each day in the range. A day without a 0930 reading has none: a later reading would be another rule."""
    by: dict[date, list[ThemeDay]] = {}
    for row in db.scalars(select(ThemeDay).where(ThemeDay.trade_date >= start, ThemeDay.trade_date <= end, ThemeDay.slot == LEADING_SLOT)):
        by.setdefault(row.trade_date, []).append(row)
    return {day: leading(rows, top) for day, rows in by.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--close", action="store_true", help="read now as the close of today")
    forced = parser.parse_args().close
    with session_factory()() as db:
        moment = now()
        print("themes", store(db, moment.astimezone(KST).date(), "close", read(db), read_at=now()) if forced else collect_due(db, moment))


if __name__ == "__main__":
    main()
