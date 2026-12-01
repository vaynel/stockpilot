"""Disclosures of the stocks the investor holds or watches, as the collector stored them."""
from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..market import disclosures
from ..models import DartCorp, Disclosure, ServiceKey, User

router = APIRouter()


class DisclosureQuery(BaseModel):
    symbol: str | None = Field(default=None, pattern=r"^[0-9A-Z]{6}$", description="이 종목의 공시만 본다. 주지 않으면 보유 종목과 관심 종목의 공시다.")
    days: int = Field(default=7, ge=1, le=30, description="오늘부터 며칠 전의 접수일까지 볼지. 수집은 30일 전까지 한다.")
    risk_only: bool = Field(default=False, description="위험 공시만 본다.")
    limit: int = Field(default=200, ge=1, le=1000, description="한 번에 받는 줄 수")


class DisclosureRow(BaseModel):
    rcept_no: str = Field(description="DART의 접수번호")
    rcept_dt: date = Field(description="DART가 접수한 날")
    symbol: str
    name: str
    report_nm: str = Field(description="보고서 이름. DART가 적은 그대로다.")
    filer_name: str = Field(description="공시를 낸 쪽. 회사이거나 지분을 보고한 주주다.")
    is_risk: bool = Field(description="보고서 이름에 위험 낱말이 있는지")
    risk_words: list[str] = Field(description="보고서 이름에서 찾은 위험 낱말")
    held: bool = Field(description="지금 보유한 종목인지")
    url: str = Field(description="DART에서 공시를 여는 주소")


class DisclosureCoverage(BaseModel):
    has_key: bool = Field(description="DART 키를 저장했는지. 없으면 다른 사용자의 키로 읽은 공시만 있다.")
    followed: int = Field(description="보유하거나 관심 그룹에 든 종목 수")
    checked: int = Field(description="그 가운데 공시를 한 번이라도 읽은 종목 수")
    unknown: list[str] = Field(description="DART에 회사 코드가 없어 공시를 읽지 않는 종목. ETF가 그렇다.")
    last_checked_at: datetime | None = Field(description="가장 최근에 공시를 읽은 시각")


class DisclosureList(BaseModel):
    start: date
    end: date
    total: int = Field(description="조건에 맞는 공시의 수. `disclosures`가 `limit`에서 잘렸는지 알 수 있다.")
    risk_words: list[str] = Field(description="위험 공시로 보는 낱말")
    coverage: DisclosureCoverage
    disclosures: list[DisclosureRow]


def body(row: Disclosure, held: set[str]) -> dict:
    return {"rcept_no": row.rcept_no, "rcept_dt": row.rcept_dt, "symbol": row.symbol, "name": row.corp_name, "report_nm": row.report_nm, "filer_name": row.filer_name, "is_risk": row.is_risk,
            "risk_words": row.risk_words.split(", ") if row.risk_words else [], "held": row.symbol in held, "url": disclosures.VIEWER + row.rcept_no}


@router.get("/disclosures", response_model=DisclosureList)
def list_disclosures(query: Annotated[DisclosureQuery, Query()], user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Stored filings, newest first. Nothing is read from DART here: the collector does that."""
    end = now().astimezone(KST).date()
    start = end - timedelta(days=query.days)
    followed = disclosures.followed(db, user.user_id)
    held = {symbol for symbol, users in disclosures.held_by(db).items() if user.user_id in users}
    if query.symbol and not db.get(DartCorp, query.symbol) and query.symbol not in followed:
        raise ApiError(404, "symbol_not_found", "symbol")
    symbols = [query.symbol] if query.symbol else followed
    corps = {c.symbol: c for c in db.scalars(select(DartCorp).where(DartCorp.symbol.in_(followed or [""])))}
    where = [Disclosure.symbol.in_(symbols or [""]), Disclosure.rcept_dt >= start, Disclosure.rcept_dt <= end] + ([Disclosure.is_risk] if query.risk_only else [])
    total = db.scalar(select(func.count()).select_from(Disclosure).where(*where))
    rows = disclosures.between(db, symbols, start, end, risk_only=query.risk_only, limit=query.limit)
    checked = [c.checked_at for c in corps.values() if c.checked_at]
    return {"start": start, "end": end, "total": total, "risk_words": list(disclosures.RISK_WORDS), "disclosures": [body(r, held) for r in rows],
            "coverage": {"has_key": db.get(ServiceKey, (user.user_id, "dart")) is not None, "followed": len(followed), "checked": len(checked),
                         "unknown": [s for s in followed if s not in corps] if db.scalar(select(func.count()).select_from(DartCorp)) else [], "last_checked_at": max(checked, default=None)}}
