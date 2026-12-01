"""What the investor chose for the whole service: the weekly goal and the pass criteria of backtests."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import audit
from ..auth import current_user
from ..backtest import service
from ..db import get_db
from ..errors import ApiError
from ..market import disclosures
from ..models import ServiceKey, User, UserSetting

router = APIRouter()


def setting_of(db: Session, user: User) -> UserSetting:
    """The row of the investor, made on first use."""
    found = db.get(UserSetting, user.user_id)
    if not found:
        found = UserSetting(user_id=user.user_id)
        db.add(found)
        db.flush()
    return found


def criteria_of(db: Session, user: User) -> dict:
    """The numbers a backtest of this investor has to show: the saved ones, or the defaults of the code."""
    found = db.get(UserSetting, user.user_id)
    return {**service.CRITERIA, **((found.criteria if found else None) or {})}


class Goal(BaseModel):
    # None: no goal.
    weekly_goal_pct: float | None = Field(default=None, gt=0, le=100, description="한 주의 목표 수익률 (%). 비우면 목표가 없다.")


class Criteria(BaseModel):
    min_trades: int = Field(ge=1, le=10000, description="최소 거래 수 (건)")
    min_return_pct: float = Field(ge=-100, le=1000, description="최소 수익률 (%)")
    min_profit_factor: float = Field(ge=0, le=100, description="최소 손익비 (번 돈을 잃은 돈으로 나눈 값)")
    max_drawdown_pct: float = Field(gt=0, le=100, description="최대 낙폭 한도 (%)")


class CriteriaAnswer(BaseModel):
    criteria: Criteria = Field(description="지금 적용되는 기준")
    defaults: Criteria = Field(description="저장한 기준이 없을 때 쓰는 값")
    custom: bool = Field(description="저장한 기준이 있는지")


def criteria_answer(db: Session, user: User) -> dict:
    found = db.get(UserSetting, user.user_id)
    return {"criteria": criteria_of(db, user), "defaults": service.CRITERIA, "custom": bool(found and found.criteria)}


@router.get("/settings/goal", response_model=Goal)
def read_goal(user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = db.get(UserSetting, user.user_id)
    return {"weekly_goal_pct": found.weekly_goal_pct if found and found.weekly_goal_pct is not None else None}


@router.put("/settings/goal", response_model=Goal)
def save_goal(body: Goal, user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = setting_of(db, user)
    before = found.weekly_goal_pct
    found.weekly_goal_pct = body.weekly_goal_pct
    audit.record(db, action="user.goal", outcome="succeeded", user_id=user.user_id, target_type="user", target_id=str(user.user_id),
                 changes={"weekly_goal_pct": [float(before) if before is not None else None, body.weekly_goal_pct]})
    db.commit()
    return {"weekly_goal_pct": found.weekly_goal_pct}


class EntryFilters(BaseModel):
    exclude_risk_disclosures: bool = Field(description="최근 30일 안에 위험 공시가 난 종목에 매매 계획을 만들지 않을지. 기본은 `false`다.")


class EntryFiltersAnswer(EntryFilters):
    risk_words: list[str] = Field(description="위험 공시로 보는 낱말. 보고서 이름에 이 낱말이 있으면 위험 공시다.")
    risk_days: int = Field(description="위험 공시를 며칠 동안 보는지")
    dart_key: bool = Field(description="DART 키를 저장했는지. 키가 없으면 이 조건을 켤 수 없다.")


def filters_answer(db: Session, user: User) -> dict:
    found = db.get(UserSetting, user.user_id)
    return {"exclude_risk_disclosures": bool(found and found.exclude_risk_disclosures), "risk_words": list(disclosures.RISK_WORDS), "risk_days": disclosures.RISK_DAYS,
            "dart_key": db.get(ServiceKey, (user.user_id, "dart")) is not None}


@router.get("/settings/entry-filters", response_model=EntryFiltersAnswer)
def read_entry_filters(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return filters_answer(db, user)


@router.put("/settings/entry-filters", response_model=EntryFiltersAnswer)
def save_entry_filters(body: EntryFilters, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What keeps a stock from getting a trade plan, beyond the strategy's own rules. It makes no order and closes no plan."""
    if body.exclude_risk_disclosures and not db.get(ServiceKey, (user.user_id, "dart")):
        # Without a key nobody reads this investor's candidates, and the switch would promise what it can not do.
        raise ApiError(409, "dart_key_required", "exclude_risk_disclosures")
    found = setting_of(db, user)
    before = found.exclude_risk_disclosures
    found.exclude_risk_disclosures = body.exclude_risk_disclosures
    audit.record(db, action="user.entry_filters", outcome="succeeded", user_id=user.user_id, target_type="user", target_id=str(user.user_id),
                 changes={"exclude_risk_disclosures": [bool(before), body.exclude_risk_disclosures]})
    db.commit()
    return filters_answer(db, user)


@router.get("/settings/criteria", response_model=CriteriaAnswer)
def read_criteria(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return criteria_answer(db, user)


@router.put("/settings/criteria", response_model=CriteriaAnswer)
def save_criteria(body: Criteria, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Saved criteria are the start of every later backtest. Verdicts already given stay as they were."""
    found = setting_of(db, user)
    before = criteria_of(db, user)
    found.criteria = body.model_dump()
    audit.record(db, action="user.criteria", outcome="succeeded", user_id=user.user_id, target_type="user", target_id=str(user.user_id),
                 changes={key: [before[key], value] for key, value in found.criteria.items() if before[key] != value})
    db.commit()
    return criteria_answer(db, user)


@router.delete("/settings/criteria", response_model=CriteriaAnswer)
def reset_criteria(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Back to the defaults of the code."""
    found = setting_of(db, user)
    before = criteria_of(db, user)
    found.criteria = None
    audit.record(db, action="user.criteria", outcome="succeeded", user_id=user.user_id, target_type="user", target_id=str(user.user_id),
                 changes={key: [before[key], value] for key, value in service.CRITERIA.items() if before[key] != value})
    db.commit()
    return criteria_answer(db, user)
