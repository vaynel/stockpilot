"""Reports: the list, one report, asking for one, deleting one."""
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..models import Report, ReportCheck, Stock, User
from ..reports import checks, service, weekly

router = APIRouter()
Kind = Literal["weekly", "stock", "portfolio"]


CheckStatus = Literal["pending", "met", "missed", "void"]


class CheckTally(BaseModel):
    total: int
    met: int = Field(description="맞은 조건의 수")
    missed: int = Field(description="틀린 조건의 수")
    pending: int = Field(description="기한이 오지 않았거나 그날의 일봉이 아직 없는 조건의 수")
    void: int = Field(description="일봉이나 지수가 끝내 없어 판정하지 못한 조건의 수")
    hit_rate_pct: float | None = Field(description="맞은 수를 맞은 수와 틀린 수의 합으로 나눈 값. 판정한 조건이 없으면 `null`이다.")


class Check(BaseModel):
    check_id: str
    report_id: str
    symbol: str
    key: str = Field(description="리포트 안에서의 조건 이름. `ma20_5d`, `close_20d`, `kospi_20d`")
    kind: Literal["close_above", "above_ma", "beats_index"] = Field(description="`close_above`는 종가가 `threshold_krw`보다 높다, `above_ma`는 종가가 `ma_days`일 이동평균보다 높다, `beats_index`는 기준일부터의 수익률이 지수보다 높다.")
    label: str = Field(description="서버의 규칙이 쓴 조건")
    note: str | None = Field(description="AI가 덧붙인 설명. 없으면 `null`이다.")
    horizon_days: int = Field(description="기준일 뒤 몇 번째 거래일의 일봉으로 판정하는지")
    made_on: date = Field(description="리포트가 읽은 마지막 일봉의 날")
    due_on: date = Field(description="판정할 것으로 보는 날. 평일로 센 날이라 휴장일이 끼면 판정은 더 늦다.")
    base_close_krw: float = Field(description="기준일의 종가")
    threshold_krw: float | None
    ma_days: int | None
    index_name: str | None
    status: CheckStatus
    judged_on: date | None = Field(description="판정에 쓴 일봉의 날")
    observed_close_krw: float | None = Field(description="판정한 날의 종가")
    observed_value: float | None = Field(description="종가와 견준 값. 넘어야 할 가격, 이동평균, 또는 지수의 수익률(%)이다.")


class CheckList(BaseModel):
    summary: CheckTally = Field(description="`status`로 좁히기 전의 합계")
    checks: list[Check]


class ReportRow(BaseModel):
    report_id: str
    kind: Kind
    symbol: str | None = Field(description="종목 리포트의 종목 코드. 다른 리포트는 `null`이다.")
    period_start: date
    period_end: date
    title: str = Field(description="목록과 본문에 표시할 제목. 주간 운용은 기간, 포트폴리오 종합은 기준일, 종목분석은 종목명과 작성일을 담는다.")
    status: Literal["writing", "done", "failed"]
    created_at: datetime
    finished_at: datetime | None
    checks_summary: CheckTally | None = Field(default=None, description="종목 리포트가 남긴 확인할 조건의 합계. 조건이 없는 리포트는 `null`이다.")


class ReportList(BaseModel):
    reports: list[ReportRow]


class ReportDetail(ReportRow):
    facts: dict | None = Field(description="서버가 계산한 숫자. 리포트의 종류마다 모양이 다르다. 작성 중에는 `null`일 수 있다.")
    body: dict | None = Field(description="제목과 문장. 주간 리포트는 `titles`에 절별 제목이 있다. 새 포트폴리오 리포트는 먼저 확인할 사항인 `priority`를 제공한다. 포트폴리오 본문에는 `conclusion`, `summary`, `verdict`, `risks`, `chapters`, `checks`가 있다.")
    sources: list | None = Field(description="읽은 공시와 뉴스")
    checks: list[Check] | None = Field(description="종목 리포트의 확인할 조건과 그 결과. 다른 리포트는 `null`이다.")
    warnings: list | None = Field(description="읽지 못한 자료의 이름")
    writer: str | None = Field(description="문장을 쓴 쪽. `rule`은 서버의 규칙이고, 그 밖에는 AI 서비스의 이름이다.")
    ai_model: str | None
    error: str | None = Field(description="실패한 까닭")


class ReportRequest(BaseModel):
    kind: Kind
    week: date | None = Field(default=None, description="주간 리포트가 다룰 주의 아무 날. 비우면 금요일부터는 이번 주, 그 전에는 지난주다.")
    symbol: str | None = Field(default=None, min_length=1, max_length=12, pattern=r"^[0-9A-Za-z]+$", description="종목 리포트가 다룰 종목 코드. `kind`가 `stock`일 때 필요하다.", examples=["005930"])


def row(report: Report, tally: dict | None = None) -> dict:
    return {"report_id": str(report.report_id), "kind": report.kind, "symbol": report.symbol, "period_start": report.period_start, "period_end": report.period_end,
            "title": service.display_title(report), "status": report.status, "created_at": report.created_at, "finished_at": report.finished_at, "checks_summary": tally}


def detail(db: Session, report: Report) -> dict:
    """The whole report. A stock report's conditions come from `report_checks`, with how each was judged."""
    found = checks.of_report(db, report.report_id) if report.kind == "stock" and report.status == "done" else None
    return {**row(report, checks.tally([c["status"] for c in found]) if found else None), "facts": report.facts, "body": report.body, "sources": report.sources, "checks": found if found is not None else report.checks,
            "warnings": report.warnings, "writer": report.ai_provider, "ai_model": report.ai_model, "error": report.error}


def mine(db: Session, user: User, report_id: str) -> Report:
    report = db.get(Report, int(report_id)) if report_id.isdigit() else None
    if not report or report.user_id != user.user_id:
        raise ApiError(404, "report_not_found", "report_id")
    return report


@router.get("/reports", response_model=ReportList)
def list_reports(kind: Kind | None = None, limit: int = Query(default=50, ge=1, le=200), user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.expire_stale(db)
    where = [Report.user_id == user.user_id] + ([Report.kind == kind] if kind else [])
    reports = db.scalars(select(Report).where(*where).order_by(Report.created_at.desc(), Report.report_id.desc()).limit(limit)).all()
    checks.judge_quietly(db)
    tallies = checks.tallies(db, [r.report_id for r in reports if r.kind == "stock"])
    return {"reports": [row(r, tallies.get(r.report_id)) for r in reports]}


@router.get("/report-checks", response_model=CheckList)
def list_checks(symbol: str | None = Query(default=None, max_length=12), status: CheckStatus | None = None, limit: int = Query(default=100, ge=1, le=500),
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    checks.judge_due(db)
    where = [Report.user_id == user.user_id] + ([ReportCheck.symbol == symbol] if symbol else [])
    mine_all = select(ReportCheck).join(Report, Report.report_id == ReportCheck.report_id).where(*where)
    statuses = list(db.scalars(select(ReportCheck.status).join(Report, Report.report_id == ReportCheck.report_id).where(*where)))
    rows = db.scalars(mine_all.where(*([ReportCheck.status == status] if status else [])).order_by(ReportCheck.due_on.desc(), ReportCheck.check_id.desc()).limit(limit))
    return {"summary": checks.tally(statuses), "checks": [checks.one(c) for c in rows]}


@router.post("/reports", response_model=ReportDetail, status_code=202)
def request_report(body: ReportRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = now().astimezone(KST).date()
    if body.kind == "portfolio":
        report = service.create_portfolio(db, user, today)
        audit.record(db, action="report.request", outcome="succeeded", user_id=user.user_id, target_type="report", target_id=str(report.report_id), changes={"kind": [None, "portfolio"]})
        db.commit()
        service.start(report.report_id)
        return detail(db, report)
    if body.kind == "stock":
        if not body.symbol:
            raise ApiError(422, "symbol_required", "symbol")
        stock = db.get(Stock, body.symbol)
        if not stock:
            raise ApiError(422, "unknown_symbol", "symbol")
        report = service.create_stock(db, user, stock.symbol, stock.name, today)
        audit.record(db, action="report.request", outcome="succeeded", user_id=user.user_id, target_type="report", target_id=str(report.report_id), changes={"kind": [None, "stock"], "symbol": [None, body.symbol]})
        db.commit()
        service.start(report.report_id)
        return detail(db, report)
    monday = weekly.monday_of(body.week) if body.week else service.week_to_report(today)
    if monday > today:
        raise ApiError(422, "week_not_started", "week")
    report = service.create_weekly(db, user, monday)
    audit.record(db, action="report.request", outcome="succeeded", user_id=user.user_id, target_type="report", target_id=str(report.report_id), changes={"kind": [None, "weekly"], "week": [None, monday.isoformat()]})
    db.commit()
    service.start(report.report_id)
    return detail(db, report)


@router.get("/reports/{report_id}", response_model=ReportDetail)
def one_report(report_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.expire_stale(db)
    report = mine(db, user, report_id)
    if report.kind == "stock":
        checks.judge_quietly(db)
    return detail(db, report)


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    report = mine(db, user, report_id)
    audit.record(db, action="report.delete", outcome="succeeded", user_id=user.user_id, target_type="report", target_id=str(report.report_id))
    db.delete(report)
    db.commit()
    return Response(status_code=204)
