"""Who bought a stock during one day, for the stock report and the stock detail."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..market import intraday_supply
from ..models import InvestorDaily, Stock, SupplySnapshot, User

router = APIRouter()


class InvestorPoint(BaseModel):
    at: str = Field(description="추정 시각 HHMM")
    foreign_mkrw: int = Field(description="외국인 누적 순매수, 백만 원. 음수는 순매도")
    institution_mkrw: int = Field(description="기관 누적 순매수, 백만 원")
    trust_mkrw: int | None = Field(description="투신. 키움 자료에만 있다")
    insurance_mkrw: int | None
    bank_mkrw: int | None
    pension_mkrw: int | None = Field(description="연기금 등")
    corporate_mkrw: int | None = Field(description="기타법인")
    state_mkrw: int | None = Field(description="국가")


class DayTotal(BaseModel):
    foreign_mkrw: int
    institution_mkrw: int


class IntradayInvestors(BaseModel):
    symbol: str
    day: date
    source: Literal["kiwoom", "kis_ranking", "none"] = Field(description="kiwoom: 종목별 장중 차트. kis_ranking: 그 시각 상위 종목에 들었을 때의 한국투자 집계. none: 장중 자료 없음")
    complete: bool = Field(description="참이면 그날의 마지막 추정까지 들어 있다")
    points: list[InvestorPoint]
    day_total: DayTotal | None = Field(description="그날의 확정 순매수. 마감 뒤에 들어온다")
    note: str | None = Field(description="장중 자료가 없거나 모자란 까닭")


@router.get("/stocks/{symbol}/intraday-investors", response_model=IntradayInvestors)
def intraday_investors(symbol: str, day: date | None = None, _: User = Depends(current_user), db: Session = Depends(get_db)):
    if db.get(Stock, symbol) is None:
        raise ApiError(404, "unknown_symbol", "symbol")
    today = now().astimezone(KST).date()
    day = day or today
    if day > today:
        raise ApiError(422, "invalid_input", "day")
    found = intraday_supply.ensure(db, symbol, day)
    points, source, note = [], found["source"], None
    if found["rows"]:
        points = [InvestorPoint(**{c: getattr(r, c) for c in InvestorPoint.model_fields}) for r in found["rows"]]
    else:
        ranked = list(db.scalars(select(SupplySnapshot).where(SupplySnapshot.trade_date == day, SupplySnapshot.symbol == symbol).order_by(SupplySnapshot.slot)))
        if ranked:
            source = "kis_ranking"
            points = [InvestorPoint(at=r.slot, foreign_mkrw=r.foreign_mkrw, institution_mkrw=r.institution_mkrw, trust_mkrw=None, insurance_mkrw=None, bank_mkrw=None,
                                    pension_mkrw=None, corporate_mkrw=None, state_mkrw=None) for r in ranked]
            note = "키움의 종목별 장중 자료가 없어, 그 시각 상위 종목에 들었을 때의 한국투자 집계를 씁니다."
        else:
            note = "그날 장중 수급을 받아 두지 못했습니다. 증권사가 지난 날의 장중 자료를 주지 않아 다시 받을 수 없습니다." if day < today else "키움 계좌가 연결돼 있지 않거나 아직 집계가 없습니다."
    total = db.get(InvestorDaily, (day, symbol))
    return IntradayInvestors(symbol=symbol, day=day, source=source, complete=found["complete"] or (source == "kis_ranking" and day < today), points=points,
                             day_total=DayTotal(foreign_mkrw=total.foreign_mkrw, institution_mkrw=total.institution_mkrw) if total else None, note=note)
