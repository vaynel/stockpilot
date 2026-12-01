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
from ..models import Report, User
from ..reports import service, weekly

router = APIRouter()
Kind = Literal["weekly", "stock", "portfolio"]


class ReportRow(BaseModel):
    report_id: str
    kind: Kind
    symbol: str | None = Field(description="종목 리포트의 종목 코드. 다른 리포트는 `null`이다.")
    period_start: date
    period_end: date
    title: str = Field(description="리포트의 결론 한 줄")
    status: Literal["writing", "done", "failed"]
    created_at: datetime
    finished_at: datetime | None


class ReportList(BaseModel):
    reports: list[ReportRow]


class ReportDetail(ReportRow):
    facts: dict | None = Field(description="서버가 계산한 숫자. 리포트의 종류마다 모양이 다르다. 작성 중에는 `null`일 수 있다.")
    body: dict | None = Field(description="제목과 문장. 주간 리포트는 `titles`에 카드 여섯 장의 제목이 있다. 포트폴리오 리포트는 `conclusion`, `summary`, `verdict`, `risks`, `chapters`, `checks`가 있다.")
    sources: list | None = Field(description="읽은 공시와 뉴스")
    checks: list | None = Field(description="확인할 조건과 그 결과")
    warnings: list | None = Field(description="읽지 못한 자료의 이름")
    writer: str | None = Field(description="문장을 쓴 쪽. `rule`은 서버의 규칙이고, 그 밖에는 AI 서비스의 이름이다.")
    ai_model: str | None
    error: str | None = Field(description="실패한 까닭")


class ReportRequest(BaseModel):
    kind: Kind
    week: date | None = Field(default=None, description="주간 리포트가 다룰 주의 아무 날. 비우면 금요일부터는 이번 주, 그 전에는 지난주다.")


def row(report: Report) -> dict:
    return {"report_id": str(report.report_id), "kind": report.kind, "symbol": report.symbol, "period_start": report.period_start, "period_end": report.period_end,
            "title": report.title, "status": report.status, "created_at": report.created_at, "finished_at": report.finished_at}


def detail(report: Report) -> dict:
    return {**row(report), "facts": report.facts, "body": report.body, "sources": report.sources, "checks": report.checks, "warnings": report.warnings,
            "writer": report.ai_provider, "ai_model": report.ai_model, "error": report.error}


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
    return {"reports": [row(r) for r in reports]}


@router.post("/reports", response_model=ReportDetail, status_code=202)
def request_report(body: ReportRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = now().astimezone(KST).date()
    if body.kind == "portfolio":
        report = service.create_portfolio(db, user, today)
        audit.record(db, action="report.request", outcome="succeeded", user_id=user.user_id, target_type="report", target_id=str(report.report_id), changes={"kind": [None, "portfolio"]})
        db.commit()
        service.start(report.report_id)
        return detail(report)
    if body.kind != "weekly":
        raise ApiError(422, "report_kind_not_ready", "kind")
    monday = weekly.monday_of(body.week) if body.week else service.week_to_report(today)
    if monday > today:
        raise ApiError(422, "week_not_started", "week")
    report = service.create_weekly(db, user, monday)
    audit.record(db, action="report.request", outcome="succeeded", user_id=user.user_id, target_type="report", target_id=str(report.report_id), changes={"kind": [None, "weekly"], "week": [None, monday.isoformat()]})
    db.commit()
    service.start(report.report_id)
    return detail(report)


@router.get("/reports/{report_id}", response_model=ReportDetail)
def one_report(report_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.expire_stale(db)
    return detail(mine(db, user, report_id))


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    report = mine(db, user, report_id)
    audit.record(db, action="report.delete", outcome="succeeded", user_id=user.user_id, target_type="report", target_id=str(report.report_id))
    db.delete(report)
    db.commit()
    return Response(status_code=204)
