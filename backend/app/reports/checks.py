"""The conditions a stock report leaves to be judged, and their judging from daily bars.

A condition is made by rule when the report is written (stock.conditions) and stored as one row of `report_checks`.
It is judged on the stock's `horizon_days`th daily bar after the day it was made, so a holiday moves the judging later
and never makes it early. The collector judges what is due every run, and so does reading the reports.

    met      the condition held on the judging day
    missed   it did not
    pending  the judging day has not come, or its bar is not stored yet
    void     the bars or the index never came: a halted stock, say. Not counted as right or wrong.
"""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..auth import now
from ..brokers.base import KST
from ..market import series
from ..models import DailyBar, Report, ReportCheck

# A check still without its bar this many days after it was due is given up.
GIVE_UP_DAYS = 14


def store(db: Session, report: Report, conditions: list[dict], notes: dict[str, str | None]) -> None:
    """Replaces the report's conditions. A report asked for again on its day is written again, and so are its conditions: none of them can be due yet."""
    db.execute(delete(ReportCheck).where(ReportCheck.report_id == report.report_id))
    for c in conditions:
        db.add(ReportCheck(report_id=report.report_id, symbol=report.symbol, note=notes.get(c["key"]), **{k: c[k] for k in (
            "key", "kind", "threshold_krw", "ma_days", "index_name", "horizon_days", "made_on", "base_close_krw", "base_index", "due_on", "label")}))
    db.flush()


def judge(db: Session, check: ReportCheck, today: date) -> None:
    """Judges one check if its day's bar is stored. Leaves it pending otherwise, or void once it is long overdue."""
    after = db.execute(select(DailyBar.trade_date, DailyBar.close_krw).where(DailyBar.symbol == check.symbol, DailyBar.trade_date > check.made_on, DailyBar.trade_date <= today)
                       .order_by(DailyBar.trade_date).limit(check.horizon_days)).all()
    overdue = today > check.due_on + timedelta(days=GIVE_UP_DAYS)
    if len(after) < check.horizon_days:
        if overdue:
            check.status, check.judged_at = "void", now()
        return
    day, close = after[-1]
    if check.kind == "close_above":
        against, met = check.threshold_krw, close > check.threshold_krw
    elif check.kind == "above_ma":
        closes = list(db.scalars(select(DailyBar.close_krw).where(DailyBar.symbol == check.symbol, DailyBar.trade_date <= day).order_by(DailyBar.trade_date.desc()).limit(check.ma_days)))
        against = sum(closes, Decimal(0)) / len(closes)
        met = close > against
    else:  # beats_index: the stock's return since the report against the index's, in percent
        index = dict(series.closes(db, check.index_name, day, day))
        if day not in index or not check.base_index:
            if overdue:
                check.status, check.judged_at = "void", now()
            return
        against = Decimal(str(round((index[day] / float(check.base_index) - 1) * 100, 2)))
        met = (close / check.base_close_krw - 1) * 100 > against
    check.status, check.judged_on, check.judged_at, check.observed_close_krw, check.observed_value = "met" if met else "missed", day, now(), close, against


def judge_due(db: Session, today: date | None = None) -> dict[str, int]:
    """Judges every pending check whose day has come. Returns how many ended each way."""
    today = today or now().astimezone(KST).date()
    count: dict[str, int] = {}
    for check in db.scalars(select(ReportCheck).where(ReportCheck.status == "pending", ReportCheck.due_on <= today).order_by(ReportCheck.check_id)):
        judge(db, check, today)
        if check.status != "pending":
            count[check.status] = count.get(check.status, 0) + 1
    db.commit()
    return count


def judge_quietly(db: Session) -> None:
    """Judging on a read: an extra that must not fail the read, such as on a database that has no `report_checks` yet."""
    try:
        with db.begin_nested():
            for check in db.scalars(select(ReportCheck).where(ReportCheck.status == "pending", ReportCheck.due_on <= now().astimezone(KST).date())):
                judge(db, check, now().astimezone(KST).date())
        db.commit()
    except Exception:  # noqa: BLE001
        pass


def one(check: ReportCheck) -> dict:
    return {"check_id": str(check.check_id), "report_id": str(check.report_id), "symbol": check.symbol, "key": check.key, "kind": check.kind, "label": check.label, "note": check.note,
            "horizon_days": check.horizon_days, "made_on": check.made_on, "due_on": check.due_on, "base_close_krw": check.base_close_krw, "threshold_krw": check.threshold_krw, "ma_days": check.ma_days,
            "index_name": check.index_name, "status": check.status, "judged_on": check.judged_on, "observed_close_krw": check.observed_close_krw, "observed_value": check.observed_value}


def of_report(db: Session, report_id: int) -> list[dict]:
    return [one(c) for c in db.scalars(select(ReportCheck).where(ReportCheck.report_id == report_id).order_by(ReportCheck.due_on, ReportCheck.check_id))]


def tally(statuses: list[str]) -> dict:
    """Counts by result, and the share that was met of those judged right or wrong."""
    met, missed = statuses.count("met"), statuses.count("missed")
    return {"total": len(statuses), "met": met, "missed": missed, "pending": statuses.count("pending"), "void": statuses.count("void"), "hit_rate_pct": round(met / (met + missed) * 100, 1) if met + missed else None}


def tallies(db: Session, report_ids: list[int]) -> dict[int, dict]:
    """The tally of each report that has checks. Empty when the table can not be read."""
    try:
        with db.begin_nested():
            rows = db.execute(select(ReportCheck.report_id, ReportCheck.status, func.count()).where(ReportCheck.report_id.in_(report_ids or [0])).group_by(ReportCheck.report_id, ReportCheck.status)).all()
    except Exception:  # noqa: BLE001
        return {}
    by: dict[int, list[str]] = {}
    for report_id, status, count in rows:
        by.setdefault(report_id, []).extend([status] * count)
    return {report_id: tally(statuses) for report_id, statuses in by.items()}
