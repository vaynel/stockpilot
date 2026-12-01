"""Research candidates: rules the investor is looking into, and the validation table that leads to adopting or rejecting each."""
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..auth import current_user, now
from ..db import get_db
from ..errors import ApiError
from ..models import BacktestRun, CandidateValidation, ResearchCandidate, Strategy, StrategyVersion, User

router = APIRouter()
LIMIT = 200


class CandidateInput(BaseModel):
    name: str = Field(min_length=1, max_length=60, description="후보의 이름. 내 후보끼리 겹칠 수 없다.")
    source: str = Field(min_length=1, max_length=300, description="출처. 공개 구현의 주소나 논문, 책의 이름")
    revision: str = Field(default="", max_length=100, description="읽은 리비전. 커밋, 판, 날짜")
    original_rule: str = Field(min_length=1, max_length=2000, description="원본의 규칙")
    local_changes: str = Field(default="", max_length=2000, description="국내 시장에 맞게 바꾼 점")
    hypothesis: str = Field(default="", max_length=1000, description="검증할 가설")
    status: Literal["open", "adopted", "rejected"] = Field(default="open", description="`open`은 검토 중, `adopted`는 채택, `rejected`는 기각")


class ValidationInput(BaseModel):
    run_id: str = Field(description="후보를 돌린 백테스트 실행. 끝난 실행이어야 한다.")
    compare_run_id: str | None = Field(default=None, description="비교 전략의 백테스트 실행. 평가 기간이 같아야 한다.")
    counter_example: str = Field(default="", max_length=1000, description="가설이 성립하지 않은 사례")
    note: str = Field(default="", max_length=1000)


class RunSummary(BaseModel):
    run_id: str
    strategy_name: str
    version_no: int
    start_date: date
    end_date: date
    trades: int | None
    return_pct: float | None = Field(description="수수료, 세금, 미끄러짐을 뺀 수익률")
    max_drawdown_pct: float | None
    profit_factor: float | None
    verdict: str | None


class ValidationRow(BaseModel):
    validation_id: str
    run: RunSummary | None = Field(description="후보의 백테스트. 실행이 지워졌으면 null")
    compare: RunSummary | None = Field(description="비교 전략의 백테스트")
    counter_example: str | None
    note: str | None
    created_at: datetime


class Candidate(BaseModel):
    candidate_id: str
    name: str
    source: str
    revision: str | None
    original_rule: str
    local_changes: str | None
    hypothesis: str | None
    status: str
    decided_at: datetime | None
    created_at: datetime
    validations: list[ValidationRow]


class CandidateList(BaseModel):
    candidates: list[Candidate]


def run_summary(db: Session, run_id: int | None) -> dict | None:
    run = db.get(BacktestRun, run_id) if run_id else None
    if not run:
        return None
    version = db.get(StrategyVersion, run.version_id)
    metrics = run.metrics or {}
    return {"run_id": str(run.run_id), "strategy_name": db.get(Strategy, version.strategy_id).name, "version_no": version.version_no, "start_date": run.start_date, "end_date": run.end_date,
            "trades": metrics.get("trades"), "return_pct": metrics.get("return_pct"), "max_drawdown_pct": metrics.get("max_drawdown_pct"), "profit_factor": metrics.get("profit_factor"), "verdict": run.verdict}


def body(db: Session, c: ResearchCandidate) -> dict:
    return {"candidate_id": str(c.candidate_id), "name": c.name, "source": c.source, "revision": c.revision, "original_rule": c.original_rule, "local_changes": c.local_changes, "hypothesis": c.hypothesis,
            "status": c.status, "decided_at": c.decided_at, "created_at": c.created_at,
            "validations": [{"validation_id": str(v.validation_id), "run": run_summary(db, v.run_id), "compare": run_summary(db, v.compare_run_id), "counter_example": v.counter_example, "note": v.note,
                             "created_at": v.created_at} for v in c.validations]}


def own_candidate(db: Session, user: User, candidate_id: str) -> ResearchCandidate:
    found = db.get(ResearchCandidate, int(candidate_id)) if candidate_id.isdigit() else None
    if not found or found.user_id != user.user_id:
        raise ApiError(404, "candidate_not_found", "candidate_id")
    return found


def finished_run(db: Session, user: User, run_id: str, field: str) -> BacktestRun:
    run = db.get(BacktestRun, int(run_id)) if run_id.isdigit() else None
    if not run or run.user_id != user.user_id:
        raise ApiError(404, "backtest_not_found", field)
    if run.status != "succeeded":
        raise ApiError(409, "backtest_not_finished", field)
    return run


def fill(c: ResearchCandidate, given: CandidateInput) -> None:
    text = lambda value: value.strip() or None  # noqa: E731
    if given.status != c.status:
        c.decided_at = None if given.status == "open" else now()
    c.name, c.source, c.revision, c.original_rule, c.local_changes, c.hypothesis, c.status = given.name.strip(), given.source.strip(), text(given.revision), given.original_rule.strip(), text(given.local_changes), text(given.hypothesis), given.status


@router.get("/research-candidates", response_model=CandidateList)
def list_candidates(user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = db.scalars(select(ResearchCandidate).where(ResearchCandidate.user_id == user.user_id).order_by(ResearchCandidate.candidate_id.desc()).limit(LIMIT)).all()
    return {"candidates": [body(db, c) for c in found]}


@router.post("/research-candidates", status_code=201, response_model=Candidate)
def add_candidate(given: CandidateInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not (given.name.strip() and given.source.strip() and given.original_rule.strip()):
        raise ApiError(422, "invalid_input", "name")
    if db.scalar(select(ResearchCandidate.candidate_id).where(ResearchCandidate.user_id == user.user_id, ResearchCandidate.name == given.name.strip())):
        raise ApiError(409, "candidate_name_taken", "name")
    made = ResearchCandidate(user_id=user.user_id, status="open")
    fill(made, given.model_copy(update={"status": "open"}))  # a decision comes after the table, never with the first entry
    db.add(made)
    db.flush()
    audit.record(db, action="candidate.create", outcome="succeeded", user_id=user.user_id, target_type="research_candidate", target_id=str(made.candidate_id), changes={"name": [None, made.name]})
    db.commit()
    return body(db, made)


@router.get("/research-candidates/{candidate_id}", response_model=Candidate)
def read_candidate(candidate_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return body(db, own_candidate(db, user, candidate_id))


@router.put("/research-candidates/{candidate_id}", response_model=Candidate)
def change_candidate(candidate_id: str, given: CandidateInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Changes what is written about a candidate, or records the decision to adopt or reject it."""
    found = own_candidate(db, user, candidate_id)
    if not (given.name.strip() and given.source.strip() and given.original_rule.strip()):
        raise ApiError(422, "invalid_input", "name")
    if db.scalar(select(ResearchCandidate.candidate_id).where(ResearchCandidate.user_id == user.user_id, ResearchCandidate.name == given.name.strip(), ResearchCandidate.candidate_id != found.candidate_id)):
        raise ApiError(409, "candidate_name_taken", "name")
    if given.status == "adopted" and not found.validations:
        # A decision to adopt rests on the table. Without a row there is nothing it rests on.
        raise ApiError(409, "candidate_not_validated", "status")
    before = found.status
    fill(found, given)
    if before != found.status:
        audit.record(db, action="candidate.decide", outcome="succeeded", user_id=user.user_id, target_type="research_candidate", target_id=candidate_id, changes={"status": [before, found.status]})
    db.commit()
    return body(db, found)


@router.delete("/research-candidates/{candidate_id}", status_code=204)
def remove_candidate(candidate_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = own_candidate(db, user, candidate_id)
    audit.record(db, action="candidate.delete", outcome="succeeded", user_id=user.user_id, target_type="research_candidate", target_id=candidate_id, changes={"name": [found.name, None]})
    db.delete(found)
    db.commit()
    return Response(status_code=204)


@router.post("/research-candidates/{candidate_id}/validations", status_code=201, response_model=Candidate)
def add_validation(candidate_id: str, given: ValidationInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Adds a row to the validation table: a finished backtest of the candidate, and one to compare it with over the same period."""
    found = own_candidate(db, user, candidate_id)
    run = finished_run(db, user, given.run_id, "run_id")
    compare = finished_run(db, user, given.compare_run_id, "compare_run_id") if given.compare_run_id else None
    if compare and (compare.run_id == run.run_id or (compare.start_date, compare.end_date) != (run.start_date, run.end_date)):
        raise ApiError(422, "periods_differ", "compare_run_id")
    found.validations.append(CandidateValidation(run_id=run.run_id, compare_run_id=compare.run_id if compare else None, counter_example=given.counter_example.strip() or None, note=given.note.strip() or None))
    db.commit()
    return body(db, found)


@router.delete("/research-candidates/{candidate_id}/validations/{validation_id}", status_code=204)
def remove_validation(candidate_id: str, validation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = own_candidate(db, user, candidate_id)
    row = next((v for v in found.validations if str(v.validation_id) == validation_id), None)
    if not row:
        raise ApiError(404, "validation_not_found", "validation_id")
    found.validations.remove(row)
    db.commit()
    return Response(status_code=204)
