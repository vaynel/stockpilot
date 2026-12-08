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


class EstimatePoint(BaseModel):
    at: str = Field(description="추정이 나온 시각 HHMM. 0930, 1000, 1120, 1320, 1430")
    foreign_qty: int = Field(description="외국인 누적 순매수, 주. 음수는 순매도")
    institution_qty: int = Field(description="기관 누적 순매수, 주")


class InstitutionParts(BaseModel):
    at: str = Field(description="키움이 추정을 올린 시각 HHMM")
    institution_mkrw: int = Field(description="기관 누적 순매수, 백만 원")
    trust_mkrw: int = Field(description="투신")
    insurance_mkrw: int = Field(description="보험")
    bank_mkrw: int = Field(description="은행")
    pension_mkrw: int = Field(description="연기금 등")
    corporate_mkrw: int = Field(description="기타법인")
    state_mkrw: int = Field(description="국가")


class DayTotal(BaseModel):
    foreign_qty: int
    institution_qty: int
    foreign_mkrw: int
    institution_mkrw: int


class IntradayInvestors(BaseModel):
    symbol: str
    day: date
    source: Literal["kis_estimate", "kis_ranking", "none"] = Field(description="kis_estimate: 종목별 추정가집계. kis_ranking: 그 시각 상위 종목에 들었을 때의 같은 추정. none: 장중 자료 없음")
    complete: bool = Field(description="참이면 그날의 마지막 추정까지 들어 있다")
    points: list[EstimatePoint]
    institution_parts: list[InstitutionParts] = Field(description="기관의 세부. 키움 장중투자자별매매차트에서 왔다. 없으면 빈 배열")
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
    source, note, complete = "kis_estimate", None, found["complete"]
    points = [EstimatePoint(at=r.at, foreign_qty=r.foreign_qty, institution_qty=r.institution_qty) for r in found["estimates"]]
    if not points:
        # The ranking holds the same estimate for the stocks that were at its top at the time it was read.
        ranked = list(db.scalars(select(SupplySnapshot).where(SupplySnapshot.trade_date == day, SupplySnapshot.symbol == symbol).order_by(SupplySnapshot.slot)))
        if ranked:
            source, complete = "kis_ranking", day < today
            points = [EstimatePoint(at=r.slot, foreign_qty=r.foreign_qty, institution_qty=r.institution_qty) for r in ranked]
            note = "종목별 추정을 받아 두지 못해, 그 시각 순위에 들었을 때의 같은 추정을 씁니다. 순위에 들지 않은 시각은 빠져 있습니다."
        else:
            source = "none"
            note = "그날 장중 수급을 받아 두지 못했습니다. 증권사가 지난 날의 장중 추정을 주지 않아 다시 받을 수 없습니다." if day < today else "증권사 계좌가 연결돼 있지 않거나 아직 추정이 없습니다."
    total = db.get(InvestorDaily, (day, symbol))
    return IntradayInvestors(symbol=symbol, day=day, source=source, complete=complete, points=points,
                             institution_parts=[InstitutionParts(**{c: getattr(r, c) for c in InstitutionParts.model_fields}) for r in found["parts"]],
                             day_total=DayTotal(foreign_qty=total.foreign_qty, institution_qty=total.institution_qty, foreign_mkrw=total.foreign_mkrw, institution_mkrw=total.institution_mkrw)
                             if total else None, note=note)
