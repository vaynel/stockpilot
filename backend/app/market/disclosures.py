"""Disclosures from DART for the stocks investors hold or watch, and which of them are risk disclosures.

    ./run.sh python -m app.market.disclosures           # reads the stocks that are due now
    ./run.sh python -m app.market.disclosures --force   # reads every held and watched stock again

DART asks for its own company code. The pairs of stock code and company code come from one file of about 120,000
companies (corpCode.xml), read once a week and kept in `dart_corps`. Each stock is then asked for its filings of the
last 30 days, a few times a day. A filing is known from the day DART received it (`rcept_dt`), so a backtest that
reads this table later can not see a filing early.

DART is reached with a key an investor stored. Filings are public and the same for everyone, so one key fills the
table for all.
"""
import argparse
import io
import xml.etree.ElementTree as ElementTree
import zipfile
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import external, notify
from ..auth import now
from ..brokers.base import KST
from ..db import session_factory
from ..models import (RISK_WORDS, Account, AccountSnapshot, DartCorp, Disclosure, PositionSnapshot, ServiceKey, StrategyAssignment, TradeCandidate, User, UserSetting, WatchGroup,
                      WatchItem)

# How far back a stock's filings are read, and how long a risk disclosure counts.
RISK_DAYS = 30
# How far back the portfolio report lists every filing.
RECENT_DAYS = 7
# A stock read this recently is left alone: about three readings in the collector's day.
EVERY = timedelta(hours=6)
CORP_LIST_EVERY = timedelta(days=7)
# Calls one run of the collector may make, so a long list of stocks does not hold the run up.
PER_RUN = 150
PAGE = 100
# A risk disclosure received longer ago than this is stored without telling anyone: the first reading of a stock goes back 30 days.
ALERT_DAYS = 3
VIEWER = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="


class DartError(Exception):
    """code is service_unavailable, service_busy (over the day's calls) or key_refused."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


def _get(path: str, params: dict, timeout: float = 20) -> httpx.Response:
    try:
        with httpx.Client(transport=external.transport, timeout=timeout) as client:
            response = client.get(external.DART + path, params=params)
    except httpx.HTTPError as error:
        raise DartError("service_unavailable", type(error).__name__) from None
    if response.status_code != 200:
        raise DartError("service_unavailable", f"HTTP {response.status_code}")
    return response


def corp_list(key: str) -> list[dict]:
    """Every company with a stock code, from DART's zipped list. A company without a stock code is not listed and is left out."""
    response = _get("/corpCode.xml", {"crtfc_key": key}, timeout=90)
    try:
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            root = ElementTree.fromstring(archive.read(archive.namelist()[0]))
    except (zipfile.BadZipFile, ElementTree.ParseError, IndexError):
        # With a wrong key DART answers a small JSON instead of the file.
        raise DartError("key_refused", "no company list") from None
    found = {}
    for item in root.iter("list"):
        symbol, code = (item.findtext("stock_code") or "").strip(), (item.findtext("corp_code") or "").strip()
        if symbol and code:
            found[symbol] = {"symbol": symbol, "corp_code": code, "corp_name": (item.findtext("corp_name") or "").strip() or symbol}
    return list(found.values())


def refresh_corps(db: Session, key: str, force: bool = False) -> int:
    """Reads DART's company list when the stored one is a week old. Returns how many pairs it stored."""
    newest = db.scalar(select(func.max(DartCorp.listed_at)))
    if newest and not force and now() - newest < CORP_LIST_EVERY:
        return 0
    rows = corp_list(key)
    for start in range(0, len(rows), 1000):
        statement = insert(DartCorp).values(rows[start: start + 1000])
        db.execute(statement.on_conflict_do_update(index_elements=["symbol"], set_={"corp_code": statement.excluded.corp_code, "corp_name": statement.excluded.corp_name, "listed_at": func.now()}))
    db.commit()
    return len(rows)


def risk_of(report_name: str) -> str | None:
    """The risk words in a report name, joined by a comma. None when there is none."""
    found = [word for word in RISK_WORDS if word in report_name.replace(" ", "")]
    return ", ".join(found) or None


def filings(key: str, corp_code: str, start: date, end: date) -> list[dict]:
    """What one company filed in the days, every page. DART must be asked with the company code: without it the answer is the whole market, a hundred at a time."""
    found, page = [], 1
    while True:
        data = _get("/list.json", {"crtfc_key": key, "corp_code": corp_code, "bgn_de": start.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"), "page_no": str(page), "page_count": str(PAGE)}).json()
        status = str(data.get("status", ""))
        if status == "013":  # nothing filed
            return found
        if status != "000":
            raise DartError({"020": "service_busy", "010": "key_refused", "011": "key_refused", "012": "key_refused", "901": "key_refused"}.get(status, "service_unavailable"), f"DART {status}")
        for row in data.get("list") or []:
            number, day = str(row.get("rcept_no", "")).strip(), str(row.get("rcept_dt", "")).strip()
            if number and len(day) == 8:
                name = str(row.get("report_nm", "")).strip()
                found.append({"rcept_no": number, "rcept_dt": datetime.strptime(day, "%Y%m%d").date(), "corp_name": str(row.get("corp_name", "")).strip(), "report_nm": name,
                              "filer_name": str(row.get("flr_nm", "")).strip(), "is_risk": risk_of(name) is not None, "risk_words": risk_of(name)})
        if page >= int(data.get("total_page") or 1):
            return found
        page += 1


def read(db: Session, key: str, symbols: list[str], today: date, every: timedelta = EVERY, limit: int | None = None) -> dict:
    """Reads the filings of the stocks that were not read lately and stores the new ones.

    Returns counts and `new_risk`: the risk disclosures stored for the first time, for whoever wants to tell someone.
    A stock DART does not know (an ETF, say) is counted in `unknown` and never asked.
    """
    count = {"read": 0, "new": 0, "failed": 0, "unknown": 0, "new_risk": [], "error": None}
    corps = {c.symbol: c for c in db.scalars(select(DartCorp).where(DartCorp.symbol.in_(symbols or [""])))}
    count["unknown"] = len(set(symbols) - set(corps))
    due = sorted((c for c in corps.values() if c.checked_at is None or now() - c.checked_at >= every), key=lambda c: (c.checked_at is not None, c.checked_at, c.symbol))
    for corp in due[:limit]:
        try:
            rows = filings(key, corp.corp_code, today - timedelta(days=RISK_DAYS), today)
        except DartError as error:
            count["failed"] += 1
            count["error"] = error.code
            if error.code != "service_unavailable":
                break  # the key is refused or the day's calls are used up: asking for the next stock would end the same way
            continue
        if rows:
            statement = insert(Disclosure).values([{**row, "symbol": corp.symbol} for row in rows]).on_conflict_do_nothing(index_elements=["rcept_no"]).returning(Disclosure.rcept_no)
            new = set(db.scalars(statement))
            count["new"] += len(new)
            count["new_risk"] += [{**row, "symbol": corp.symbol} for row in rows if row["rcept_no"] in new and row["is_risk"]]
        corp.checked_at = now()
        db.commit()
        count["read"] += 1
    return count


def held_by(db: Session) -> dict[str, set[int]]:
    """Which investors hold each stock now, by the newest balance of each connected account."""
    found: dict[str, set[int]] = {}
    for account in db.scalars(select(Account).where(Account.connection_status == "connected")):
        newest = db.scalar(select(AccountSnapshot.snapshot_id).where(AccountSnapshot.account_id == account.account_id).order_by(AccountSnapshot.as_of.desc()).limit(1))
        for symbol in db.scalars(select(PositionSnapshot.symbol).where(PositionSnapshot.snapshot_id == newest, PositionSnapshot.position_qty > 0)) if newest else []:
            found.setdefault(symbol, set()).add(account.user_id)
    return found


def alert(db: Session, new_risk: list[dict], today: date) -> int:
    """Stores a notification for each investor who holds a stock with a new risk disclosure. One per investor and filing, whoever read it first."""
    held, count = held_by(db), 0
    for row in new_risk:
        if row["rcept_dt"] < today - timedelta(days=ALERT_DAYS):
            continue
        for user_id in sorted(held.get(row["symbol"], ())):
            notify.emit(db, user_id, "risk_disclosure", f"[보유 종목 위험 공시] {row['corp_name']}({row['symbol']}) {row['rcept_dt'].month}월 {row['rcept_dt'].day}일 접수: {row['report_nm']}. "
                        f"위험 낱말: {row['risk_words']}. {VIEWER}{row['rcept_no']}", dedupe=f"risk_disclosure:{user_id}:{row['rcept_no']}")
            count += 1
    db.commit()
    return count


def followed(db: Session, user_id: int | None = None) -> list[str]:
    """The stocks whose filings are read: held or in a watch group. Of one investor, or of everyone."""
    held = held_by(db)
    watched = select(WatchItem.symbol).join(WatchGroup, WatchGroup.group_id == WatchItem.group_id)
    if user_id is not None:
        watched = watched.where(WatchGroup.user_id == user_id)
    return sorted({s for s, users in held.items() if user_id is None or user_id in users} | set(db.scalars(watched)))


def candidates(db: Session, today: date) -> set[str]:
    """Today's candidates of the wide assignments of investors who keep risk disclosure stocks out. Empty while nobody turned that on."""
    return set(db.scalars(select(TradeCandidate.symbol).join(StrategyAssignment, StrategyAssignment.assignment_id == TradeCandidate.assignment_id)
                          .join(Account, Account.account_id == StrategyAssignment.account_id).join(UserSetting, UserSetting.user_id == Account.user_id)
                          .where(TradeCandidate.trade_date == today, StrategyAssignment.enabled, UserSetting.exclude_risk_disclosures)))


def any_key(db: Session) -> str | None:
    """A DART key of any investor with data of their own, for the collector."""
    user_id = db.scalar(select(ServiceKey.user_id).join(User, User.user_id == ServiceKey.user_id).where(ServiceKey.provider == "dart", User.views_user_id.is_(None)).order_by(ServiceKey.user_id).limit(1))
    return external.key_of(db, user_id, "dart") if user_id else None


def collect_due(db: Session, moment: datetime, force: bool = False) -> dict | None:
    """Reads the held and watched stocks that are due, and the day's candidates of investors who keep risk disclosure stocks out. None without a DART key."""
    key = any_key(db)
    if not key:
        return None
    listed = refresh_corps(db, key)
    today = moment.astimezone(KST).date()
    found = read(db, key, sorted(set(followed(db)) | candidates(db, today)), today, every=timedelta(0) if force else EVERY, limit=None if force else PER_RUN)
    return {**found, "listed": listed, "alerts": alert(db, found["new_risk"], today)}


def between(db: Session, symbols: list[str], start: date, end: date, risk_only: bool = False, limit: int | None = None) -> list[Disclosure]:
    """Stored filings of the stocks in the days, newest first."""
    where = [Disclosure.symbol.in_(symbols or [""]), Disclosure.rcept_dt >= start, Disclosure.rcept_dt <= end] + ([Disclosure.is_risk] if risk_only else [])
    return list(db.scalars(select(Disclosure).where(*where).order_by(Disclosure.rcept_dt.desc(), Disclosure.rcept_no.desc()).limit(limit)))


def risky(db: Session, symbols: list[str], today: date) -> dict[str, list[Disclosure]]:
    """The risk disclosures of the last 30 days, by stock."""
    found: dict[str, list[Disclosure]] = {}
    for row in between(db, symbols, today - timedelta(days=RISK_DAYS), today, risk_only=True):
        found.setdefault(row.symbol, []).append(row)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="read every held and watched stock again")
    forced = parser.parse_args().force
    with session_factory()() as db:
        found = collect_due(db, now(), force=forced)
        print("disclosures", "no DART key" if found is None else {k: v if k != "new_risk" else len(v) for k, v in found.items()})


if __name__ == "__main__":
    main()
