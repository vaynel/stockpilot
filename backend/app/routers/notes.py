"""Notes written for the investor to read: the explanation of a plan or of a day of plans, and the questions for a day's journal.

A note is made when it is asked for (`POST`) and the newest one is kept and read back (`GET`). Writing a note sends no
order and changes no plan, assignment or switch.
"""
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import notes
from ..auth import current_user
from ..db import get_db
from ..errors import ApiError
from ..models import Account, AiNote, TradePlan, User
from ..trading import executor

router = APIRouter()


class Note(BaseModel):
    kind: Literal["plan", "trade_day", "journal_questions"]
    date: date
    plan_id: str | None = Field(description="설명한 계획. 하루의 설명과 복기 질문은 `null`이다.")
    lines: list[str] = Field(description="설명의 문장이나 복기 질문. 읽는 순서다. 아직 만들지 않았으면 빈 배열이다.", examples=[["전일 고가 돌파 v1 전략이 2026-11-30에 삼성전자 종목의 계획을 만들었다.", "마감할 때까지 진입 신호가 나지 않아 사지 않았다."]])
    writer: Literal["rule", "ai"] | None = Field(description="쓴 쪽. `rule`은 서버의 규칙, `ai`는 고른 AI다. 아직 만들지 않았으면 `null`이다.")
    ai_provider: str | None
    ai_model: str | None
    warnings: list[str] = Field(description="AI의 답에서 버린 것. `ai_number:2`는 받지 않은 숫자가 든 둘째 문장을 버렸다는 뜻이다.")
    created_at: datetime | None = Field(description="만든 시각. 아직 만들지 않았으면 `null`이다.")


def body(kind: str, day: date, plan_id: int | None, note: AiNote | None) -> dict:
    return {"kind": kind, "date": day, "plan_id": str(plan_id) if plan_id else None, "lines": note.lines if note else [], "writer": ("ai" if note.ai_provider else "rule") if note else None,
            "ai_provider": note.ai_provider if note else None, "ai_model": note.ai_model if note else None, "warnings": (note.warnings or []) if note else [], "created_at": note.created_at if note else None}


def own_plan(db: Session, user: User, plan_id: str) -> TradePlan:
    plan = db.get(TradePlan, int(plan_id)) if plan_id.isdigit() else None
    if not plan or db.get(Account, plan.account_id).user_id != user.user_id:
        raise ApiError(404, "plan_not_found", "plan_id")
    return plan


def past(day: date) -> date:
    if day > executor.today():
        raise ApiError(422, "future_date", "day")
    return day


@router.get("/trading/plans/{plan_id}/explanations", response_model=Note)
def read_plan_explanation(plan_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The explanation kept for one plan. Not made yet: no lines."""
    plan = own_plan(db, user, plan_id)
    return body("plan", plan.trade_date, plan.plan_id, notes.find(db, user, "plan", plan.trade_date, plan.plan_id))


@router.post("/trading/plans/{plan_id}/explanations", status_code=201, response_model=Note)
def write_plan_explanation(plan_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Writes the explanation of one plan from its record and keeps it in place of the one before. No order is sent."""
    plan = own_plan(db, user, plan_id)
    return body("plan", plan.trade_date, plan.plan_id, notes.explain_plan(db, user, plan))


@router.get("/trading/days/{day}/explanations", response_model=Note)
def read_day_explanation(day: date, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The explanation kept for one day of plans and passed-over candidates. Not made yet: no lines."""
    return body("trade_day", day, None, notes.find(db, user, "trade_day", day))


@router.post("/trading/days/{day}/explanations", status_code=201, response_model=Note)
def write_day_explanation(day: date, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Writes the explanation of one day: the plans that were made and the candidates that got none, with the reasons."""
    facts = notes.day_facts(db, user, past(day))
    if not facts["plans"]["total"] and not facts["skipped"]["total"]:
        raise ApiError(409, "nothing_to_explain", "day")
    return body("trade_day", day, None, notes.explain_day(db, user, day, facts))


@router.get("/journal/days/{day}/questions", response_model=Note)
def read_journal_questions(day: date, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The questions kept for one day. Not made yet: no lines."""
    return body("journal_questions", day, None, notes.find(db, user, "journal_questions", day))


@router.post("/journal/days/{day}/questions", status_code=201, response_model=Note)
def write_journal_questions(day: date, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Writes three or four questions for looking back on one day, from its trades and the journal. The journal is not changed."""
    facts = notes.journal_facts(db, user, past(day))
    if not facts["trades"] and not facts["memo"] and not facts["next_plan"]:
        raise ApiError(409, "nothing_to_review", "day")
    return body("journal_questions", day, None, notes.ask_journal(db, user, day, facts))
