"""Collect DART accounts and annual share counts for research."""
import argparse
import logging
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from itertools import batched

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth import now
from ..brokers.base import KST
from ..db import session_factory
from ..models import DartCorp, DartFinancial, DartFinancialCheck, DartFinancialDay, DartShare
from . import disclosures, market_daily

ANNUAL = "11011"
DAILY_LIMIT = 15_000
INTERVAL = 0.2
ESTIMATED_RESPONSE = 0.5
ACCOUNTS = {
    "자산총계": "assets", "부채총계": "liabilities", "자본총계": "equity",
    "매출액": "revenue", "수익(매출액)": "revenue", "영업수익": "revenue", "매출": "revenue",
    "영업이익": "operating_income", "영업이익(손실)": "operating_income", "영업손익": "operating_income",
    "당기순이익": "net_income", "당기순이익(손실)": "net_income", "당기순손익": "net_income",
    "분기순이익": "net_income", "분기순이익(손실)": "net_income",
    "반기순이익": "net_income", "반기순이익(손실)": "net_income",
    "지배기업의소유주에게귀속되는당기순이익(손실)": "owners_income",
    "지배기업의소유주에게귀속되는당기순이익": "owners_income",
    "지배기업소유주지분순이익": "owners_income", "지배주주순이익": "owners_income",
    "지배주주귀속당기순이익": "owners_income", "당기순이익(지배주주)": "owners_income",
    "당기순이익(지배)": "owners_income", "당기순이익(지배기업소유주지분)": "owners_income",
    "지배기업소유주지분당기순이익": "owners_income", "지배주주지분순이익": "owners_income",
}


def _today() -> date:
    return now().astimezone(KST).date()


def _amount(raw: object) -> Decimal | None:
    value = str(raw).strip().replace(",", "").replace("−", "-")
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1].strip()
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _count(raw: object) -> int | None:
    amount = _amount(raw)
    return int(amount) if amount is not None and amount == amount.to_integral_value() else None


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _account(row: dict) -> dict | None:
    name = str(row.get("account_nm", "")).strip()
    account = ACCOUNTS.get("".join(name.split()))
    if not account or row.get("fs_div") not in ("CFS", "OFS"):
        return None
    return dict(fs_div=row["fs_div"], account=account, account_nm=name, currency=row.get("currency") or None,
                thstrm_dt=row.get("thstrm_dt") or None, amount=_amount(row.get("thstrm_amount")),
                ytd_amount=_amount(row.get("thstrm_add_amount")))


def _shares(row: dict) -> dict | None:
    label = str(row.get("se") or "").strip()
    if "".join(label.split()) in ("", "-", "합계", "계", "비고"):
        return None
    return dict(share_class=label, stlm_dt=_date(str(row.get("stlm_dt"))), issued=_count(row.get("istc_totqy")),
                treasury=_count(row.get("tesstk_co")), circulating=_count(row.get("distb_stock_co")))


def as_of(model: type[DartFinancial] | type[DartShare], trade_date: date):
    """Latest known receipt per company and reporting period, effective the next trading day."""
    period = (model.corp_code, model.bsns_year, model.reprt_code)
    latest = select(*period, func.max(model.rcept_no)).where(model.rcept_dt < trade_date).group_by(*period)
    return select(model).where(tuple_(*period, model.rcept_no).in_(latest))


@dataclass(frozen=True)
class Batch:
    year: int
    report: str
    codes: tuple[str, ...]


def _plan(db: Session, kind: str, reports: list[str], first: int, last: int, refresh_before: date | None):
    excluded = market_daily._holdout()
    pairs = db.execute(select(DartCorp.symbol, DartCorp.corp_code).order_by(DartCorp.symbol)).all()
    # A company may have more than one stock code. Never request a company tied to a holdout.
    blocked = {code for symbol, code in pairs if symbol in excluded}
    symbols = {symbol: code for symbol, code in pairs if code not in blocked}
    codes = sorted(set(symbols.values()))
    check = DartFinancialCheck
    done = select(check.corp_code).where(check.kind == kind)
    if refresh_before:
        done = done.where(check.checked_on >= refresh_before)
    jobs = []
    for report in reports:
        for year in range(first, last + 1):
            seen = set(db.scalars(done.where(check.reprt_code == report, check.bsns_year == year)))
            if kind == "shares":
                # One call a company and year. Where the accounts were asked for and no annual report came, there is none.
                seen |= set(db.scalars(select(check.corp_code).where(
                    check.kind == "accounts", check.reprt_code == report, check.bsns_year == year, check.status.in_(("013", "missing")))))
            pending = (code for code in codes if code not in seen)
            jobs.extend(Batch(year, report, group) for group in batched(pending, 1 if kind == "shares" else 100))
    return symbols, jobs


def _reserve(db: Session, day: date, limit: int) -> bool:
    """Count the attempt before sending it, even if the process dies during the call."""
    quota = DartFinancialDay
    stmt = insert(quota).values(day=day, calls=1).on_conflict_do_update(
        index_elements=[quota.day], set_={"calls": quota.calls + 1},
        where=(quota.calls < limit) & ~quota.blocked,
    ).returning(quota.calls)
    allowed = db.scalar(stmt) is not None
    db.commit()
    return allowed


def _request(key: str, kind: str, batch: Batch) -> dict:
    path = "/stockTotqySttus.json" if kind == "shares" else "/fnlttMultiAcnt.json"
    params = dict(crtfc_key=key, corp_code=",".join(batch.codes), bsns_year=str(batch.year), reprt_code=batch.report)
    # HTTPX logs the complete request URL at INFO, including the query string.
    logger = logging.getLogger("httpx")
    previous, logger.disabled = logger.disabled, True
    try:
        data = disclosures._get(path, params).json()
    finally:
        logger.disabled = previous
    if not isinstance(data, dict) or data.get("status") not in ("000", "013", "020"):
        status = str(data.get("status")) if isinstance(data, dict) else ""
        raise disclosures.DartError(status if re.fullmatch(r"[0-9]{3}", status) else "invalid_response")
    if data["status"] == "000":
        rows = data.get("list")
        if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
            raise disclosures.DartError("invalid_response")
    return data


def _save(db: Session, kind: str, batch: Batch, day: date, data: dict, symbols: dict, by_code: dict) -> Counter:
    statuses = dict.fromkeys(batch.codes, "013" if data["status"] == "013" else "missing")
    rows = []
    items = data["list"] if data["status"] == "000" else []
    for item in items:
        # The multi-company guide lists stock_code in the response, without requiring corp_code.
        symbol = str(item.get("stock_code") or "").strip()
        code = str(item.get("corp_code") or "").strip() or symbols.get(symbol)
        if code not in statuses or (symbol and symbols.get(symbol) != code):
            continue
        if statuses[code] != "saved":
            statuses[code] = "skipped"
        if str(item.get("bsns_year", batch.year)) != str(batch.year) or item.get("reprt_code", batch.report) != batch.report:
            continue
        receipt = str(item.get("rcept_no") or "").strip()
        received = _date(receipt[:8]) if re.fullmatch(r"[0-9]{14}", receipt) else None
        values = _shares(item) if kind == "shares" else _account(item)
        if received and values:
            rows.append(dict(corp_code=code, symbol=symbol or by_code[code], bsns_year=batch.year,
                             reprt_code=batch.report, rcept_no=receipt, rcept_dt=received, **values))
            statuses[code] = "saved"
    counts = Counter(statuses.values())
    if rows:
        model = DartShare if kind == "shares" else DartFinancial
        stmt = insert(model).values(rows).on_conflict_do_nothing().returning(model.rcept_no)
        counts["new"] = len(db.scalars(stmt).all())
    checks = [dict(kind=kind, reprt_code=batch.report, bsns_year=batch.year, corp_code=code, status=status, checked_on=day)
              for code, status in statuses.items()]
    statement = insert(DartFinancialCheck).values(checks)
    db.execute(statement.on_conflict_do_update(index_elements=list(DartFinancialCheck.__table__.primary_key),
                                              set_={"status": statement.excluded.status, "checked_on": day}))
    db.commit()
    return counts


def collect(db: Session, *, first: int = 2015, last: int | None = None, shares: bool = False,
            half: bool = False, quarters: bool = False, daily_limit: int = DAILY_LIMIT,
            interval: float = INTERVAL, refresh_before: date | None = None) -> dict:
    today = _today()
    last = today.year if last is None else last
    if not 2015 <= first <= last <= today.year or (refresh_before and refresh_before > today):
        raise ValueError("사업연도는 2015년부터 올해까지, 재조회 기준일은 오늘까지 지정하세요.")
    if not 1 <= daily_limit < 20_000 or interval <= 0 or not math.isfinite(interval):
        raise ValueError("하루 호출 상한은 1~19,999회, 간격은 양수로 지정하세요.")
    if shares and (half or quarters):
        raise ValueError("주식 수는 사업보고서만 받습니다.")
    kind = "shares" if shares else "accounts"
    reports = [ANNUAL] + (["11012"] if half else []) + (["11013", "11014"] if quarters else [])
    symbols, jobs = _plan(db, kind, reports, first, last, refresh_before)
    by_code = {code: symbol for symbol, code in symbols.items()}
    quota = db.get(DartFinancialDay, today)
    left = daily_limit
    if quota:
        left = 0 if quota.blocked else max(0, daily_limit - quota.calls)
    days = int(bool(jobs)) + math.ceil(max(0, len(jobs) - left) / daily_limit)
    seconds = max(0, len(jobs) - 1) * interval + len(jobs) * ESTIMATED_RESPONSE
    print(f"{kind} 대상 {len(by_code):,}개사, 예상 {len(jobs):,}회, 오늘 남은 한도 {left:,}회, "
          f"오늘부터 {days}일, 실행 시간 약 {seconds:,.0f}초 (응답당 {ESTIMATED_RESPONSE}초 가정)", flush=True)
    key = disclosures.any_key(db) if jobs else None
    counts = Counter()
    stop = "complete"
    for batch in jobs:
        if not key:
            stop = "no_key"
            break
        if counts["calls"]:
            time.sleep(interval)
        day = _today()
        if not _reserve(db, day, daily_limit):
            stop = "daily_limit"
            break
        counts["calls"] += 1
        try:
            data = _request(key, kind, batch)
        except (disclosures.DartError, ValueError) as error:
            stop = getattr(error, "code", "invalid_response")
            break
        if data["status"] == "020":
            db.execute(update(DartFinancialDay).where(DartFinancialDay.day == day).values(blocked=True))
            db.commit()
            stop = "020"
            break
        counts.update(_save(db, kind, batch, day, data, symbols, by_code))
        counts["completed"] += 1
    result = {name: counts[name] for name in ("calls", "completed", "new", "saved", "013", "missing", "skipped")}
    result.update(stop=stop, remaining=len(jobs) - counts["completed"])
    print(kind, result, flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="first", type=int, default=2015)
    parser.add_argument("--to", dest="last", type=int)
    parser.add_argument("--shares", action="store_true", help="사업보고서의 주식 수만 수집")
    parser.add_argument("--half", action="store_true", help="반기보고서 추가")
    parser.add_argument("--quarters", action="store_true", help="1분기와 3분기 보고서 추가")
    parser.add_argument("--daily-limit", type=int, default=DAILY_LIMIT)
    parser.add_argument("--interval", type=float, default=INTERVAL, help="응답 뒤 대기 시간(초)")
    parser.add_argument("--refresh-before", type=date.fromisoformat, help="지정한 날 전에 조회한 회사도 다시 수집")
    args = parser.parse_args()
    with session_factory()() as db:
        try:
            result = collect(db, **vars(args))
        except (ValueError, market_daily.CollectionError) as error:
            parser.error(str(error))
    if result["stop"] not in ("complete", "daily_limit", "020"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
