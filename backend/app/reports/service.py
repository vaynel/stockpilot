"""Makes a report: a row first, then the numbers and titles in a thread, so the request answers at once.

    ./run.sh python -m app.reports.service --weekly   # the report of the week that just ended, for every investor
"""
import argparse
import threading
from datetime import date, timedelta

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import now
from ..brokers.base import KST
from ..db import session_factory
from .. import external
from ..market import disclosures, series
from ..models import DartCorp, Report, User
from . import causes, checks, filings, finance, portfolio, stock, weekly, writer

# A report still being written after this long is taken as failed.
STALE_MINUTES = 10


def week_to_report(today: date) -> date:
    """The Monday of the week a report asked for today covers: this week from Friday on, last week before that."""
    monday = weekly.monday_of(today)
    return monday if today.weekday() >= 4 else monday - timedelta(days=7)


def display_title(report: Report) -> str:
    """Identify a report even when an older row used its conclusion as its title."""
    if report.kind == "weekly":
        end_format = "%m.%d" if report.period_start.year == report.period_end.year else "%y.%m.%d"
        return f"{report.period_start:%y.%m.%d}~{report.period_end:{end_format}} 주간 운용 리포트"
    if report.kind == "portfolio":
        return f"{report.period_end:%y.%m.%d} 포트폴리오 종합 리포트"
    return report.title


def create_weekly(db: Session, user: User, monday: date) -> Report:
    """One weekly report per investor and week: asking again rewrites the same row."""
    report = db.scalar(select(Report).where(Report.user_id == user.user_id, Report.kind == "weekly", Report.period_start == monday))
    if report is None:
        report = Report(user_id=user.user_id, kind="weekly", period_start=monday, period_end=monday + timedelta(days=4))
        db.add(report)
    report.title = display_title(report)
    report.status, report.error, report.finished_at, report.created_at = "writing", None, None, now()
    db.flush()
    return report


def create_portfolio(db: Session, user: User, today: date) -> Report:
    """One portfolio report per investor and day: asking again on the same day rewrites the same row."""
    report = db.scalar(select(Report).where(Report.user_id == user.user_id, Report.kind == "portfolio", Report.period_end == today))
    if report is None:
        report = Report(user_id=user.user_id, kind="portfolio", period_start=today - timedelta(days=7 * portfolio.WEEKS), period_end=today)
        db.add(report)
    report.title = display_title(report)
    report.status, report.error, report.finished_at, report.created_at = "writing", None, None, now()
    db.flush()
    return report


def create_stock(db: Session, user: User, symbol: str, name: str, today: date) -> Report:
    """One stock report per investor, stock and day: asking again on the same day rewrites the same row."""
    report = db.scalar(select(Report).where(Report.user_id == user.user_id, Report.kind == "stock", Report.symbol == symbol, Report.period_end == today))
    if report is None:
        report = Report(user_id=user.user_id, kind="stock", symbol=symbol, period_start=today - timedelta(days=stock.CHART_DAYS), period_end=today)
        db.add(report)
    report.title = stock.title_of(name, today)
    report.status, report.error, report.finished_at, report.created_at = "writing", None, None, now()
    db.flush()
    return report


def read_disclosures(db: Session, user: User, today: date, symbols: list[str] | None = None) -> list[str]:
    """Brings the filings of the held stocks, or of the stocks named, up to date with the investor's own DART key. Returns what went wrong, as warnings.

    Without a key nothing is read. What the collector stored with another key is still used.
    """
    key = external.key_of(db, user.user_id, "dart")
    if not key:
        return []
    try:
        disclosures.refresh_corps(db, key)
        held = symbols if symbols is not None else [symbol for symbol, users in disclosures.held_by(db).items() if user.user_id in users]
        found = disclosures.read(db, key, held, today, every=timedelta(hours=1))
        disclosures.alert(db, found["new_risk"], today)  # the same message the collector would store, once
        return ["disclosures:" + found["error"]] if found["error"] else []
    except disclosures.DartError as error:
        db.rollback()
        return ["disclosures:" + error.code]


def write_portfolio(db: Session, report: Report, user: User) -> None:
    today = report.period_end
    try:  # beta and the eight weeks need KOSPI for about five months
        series.refresh_index(db, "kospi", today - timedelta(days=160), today)
    except Exception:  # noqa: BLE001
        db.rollback()
    doubts = read_disclosures(db, user, today)
    found = portfolio.facts(db, user, today)
    body = portfolio.text(found)
    report.facts, report.body = jsonable_encoder(found), body
    filed = found["disclosures"] or {}
    seen = {d["rcept_no"]: d for d in filed.get("risk", []) + filed.get("recent", [])}
    report.sources = jsonable_encoder([{"kind": "disclosure", "title": f"{d['name']} {d['report_nm']}", "url": d["url"], "date": d["date"], "source": "DART", "symbol": d["symbol"]} for d in seen.values()])
    report.warnings = (["themes"] if found["themes"] is None else []) + (["disclosures"] if found["disclosures"] is None else []) + doubts + [name for name, missing in (("kospi", found["risk"]["beta"] is None), ("versus", found["versus"] is None), ("bars", bool(found["unpriced"]))) if missing]
    # The sentences came from the rule in portfolio.text, not from a language model.
    report.ai_provider, report.ai_model = "rule", None
    report.status, report.error = "done", None


def write_stock(db: Session, report: Report, user: User) -> None:
    today = report.period_end
    try:  # the comparison with the market needs KOSPI for as long as the stock's bars go back
        series.refresh_index(db, stock.INDEX, today - timedelta(days=stock.BACK_DAYS), today)
    except Exception:  # noqa: BLE001
        db.rollback()
    doubts = read_disclosures(db, user, today, [report.symbol])
    found = stock.facts(db, user, report.symbol, today)
    key, corp = external.key_of(db, user.user_id, "dart"), db.get(DartCorp, report.symbol)
    found["finance"], finance_doubts = finance.of(db, key, report.symbol, found["price"]["close_krw"] if found["price"] else None, today)
    if found["disclosures"]:
        filings.read(key, corp.corp_code if corp else None, found["disclosures"]["rows"])
    body = stock.text(found)
    body["limits"] += [stock.LIMITS[doubt.split(":")[0]] for doubt in finance_doubts]
    read, news_doubts = stock.read_news(db, user, found, today)
    if read is None:
        body["limits"].append(stock.LIMITS["news"])
    # The rule wrote the report. A chosen language model rewrites the conclusion and explains the conditions; the conditions themselves stay the rule's.
    answer, ai_doubts = stock.write(db, user, found, body, read)
    report.facts, report.body = jsonable_encoder(found), jsonable_encoder(body)
    report.sources = jsonable_encoder(stock.sources(found, read))
    report.warnings = stock.missing(found) + doubts + finance_doubts + news_doubts + ai_doubts
    report.ai_provider, report.ai_model = (answer.provider, answer.model) if answer else ("rule", None)
    report.input_tokens, report.output_tokens = (answer.input_tokens, answer.output_tokens) if answer else (None, None)
    checks.store(db, report, found["checks"], {c["key"]: c["note"] for c in body["checks"]})
    report.status, report.error = "done", None


def write(db: Session, report: Report) -> None:
    """Fills the report in place. A failure is recorded on the row, never raised."""
    try:
        user = db.get(User, report.user_id)
        if report.kind == "portfolio":
            write_portfolio(db, report, user)
            report.finished_at = now()
            db.commit()
            return
        if report.kind == "stock":
            write_stock(db, report, user)
            report.finished_at = now()
            db.commit()
            return
        if report.kind != "weekly":
            raise ValueError(f"unknown report kind {report.kind}")
        today = now().astimezone(KST).date()
        try:  # the market card reads what is stored: bring it up to date first, and go on with what there is if the broker fails
            series.refresh(db, report.period_start - timedelta(days=14), min(today, report.period_end + timedelta(days=1)))
        except Exception:  # noqa: BLE001
            db.rollback()
        found = weekly.facts(db, user, report.period_start, today)
        # The rule writes the titles first. A chosen language model then rewrites them, and each of its titles is kept only if its numbers are ours.
        # With a Tavily key the week's news is read for what moved most. Without one the report is written as before.
        picked, news_doubts = causes.read_news(db, user, found, today)
        titles, answer, doubts = writer.titles(db, user, found, weekly.titles(found))
        explained, why_doubts = causes.explain(db, user, found, picked) if picked is not None else (None, [])
        written = weekly.prose(found)
        report.facts, report.body = jsonable_encoder(found), {"titles": titles, "summary": written["summary"], "chapters": written["chapters"]}
        report.sources = jsonable_encoder(causes.sources(picked, found)) if picked is not None else None
        report.warnings = [name for name, value in (("indices", found["market"]["indices"]), ("investors", found["market"]["investors"]),
                                                    ("tiles", found["market"]["tiles"]), ("news", picked), ("night_futures", found["next"]["night_futures_pct"])) if value is None] + news_doubts + doubts + why_doubts
        wrote = [a for a in (answer, explained) if a]
        report.ai_provider, report.ai_model = (wrote[0].provider, wrote[0].model) if wrote else ("rule", None)
        report.input_tokens = sum(a.input_tokens or 0 for a in wrote) if wrote else None
        report.output_tokens = sum(a.output_tokens or 0 for a in wrote) if wrote else None
        report.status, report.error = "done", None
    except Exception as error:  # noqa: BLE001  a broken report must not take the server down
        db.rollback()
        report = db.get(Report, report.report_id)
        report.status, report.error = "failed", f"{type(error).__name__}: {error}"[:300]
    report.finished_at = now()
    db.commit()


def execute(report_id: int) -> None:
    with session_factory()() as db:
        report = db.get(Report, report_id)
        if report:
            write(db, report)


def start(report_id: int) -> None:
    threading.Thread(target=execute, args=(report_id,), daemon=True, name=f"report-{report_id}").start()


def expire_stale(db: Session) -> None:
    """A report whose writer died stays `writing` forever. Reading the list ends it."""
    limit = now() - timedelta(minutes=STALE_MINUTES)
    for report in db.scalars(select(Report).where(Report.status == "writing", Report.created_at < limit)):
        report.status, report.error, report.finished_at = "failed", "the report was not finished in time", now()
    db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weekly", action="store_true", help="write the weekly report of every investor")
    if not parser.parse_args().weekly:
        parser.error("nothing to do: pass --weekly")
    with session_factory()() as db:
        monday = week_to_report(now().astimezone(KST).date())
        made = 0
        for user in db.scalars(select(User).where(User.views_user_id.is_(None))):
            report = create_weekly(db, user, monday)
            db.commit()
            write(db, report)
            made += 1
        print(f"weekly reports {made} for the week of {monday}")


if __name__ == "__main__":
    main()
