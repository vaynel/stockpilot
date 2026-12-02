"""The catalog of factors with the newest measurement of each, and the factors an investor registered."""
import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import audit, factors
from ..auth import current_user
from ..backtest import service
from ..db import get_db
from ..errors import ApiError
from ..models import FactorStat, Strategy, User, UserFactor
from ..strategy import composed

router = APIRouter()
log = logging.getLogger(__name__)
# An investor registers this many factors at most.
LIMIT = 50


def body(factor: factors.Factor, stat: FactorStat | None, users: list[dict], row: UserFactor | None = None) -> dict:
    fifths = stat.fifths if stat else None
    return {"key": factor.key, "name": factor.name, "group": factor.group, "source": factor.source, "formula": factor.formula, "unit": factor.unit, "kind": factor.kind, "period": factor.period,
            "available": factor.available, "strategies": users,
            # True for a factor the investor registered. Such a factor is not measured.
            "custom": row is not None, "definition_version": row.definition_version if row else None, "created_at": row.created_at if row else None,
            # None until the factor was measured. The numbers come from the research stocks only.
            "stat": {"computed_at": stat.computed_at, "start_date": stat.start_date, "end_date": stat.end_date, "symbol_count": stat.symbol_count, "day_count": stat.day_count,
                     "horizon_days": stat.horizon_days, "ic": stat.ic, "ic_ir": stat.ic_ir, "fifths": fifths, "monthly": stat.monthly, "turnover_pct": stat.turnover_pct, "condition": stat.condition,
                     "spread_pct": round(fifths[4] - fifths[0], 3) if fifths and fifths[0] is not None and fifths[4] is not None else None} if stat and stat.day_count else None}


def users_of(db: Session) -> dict[str, list[dict]]:
    """The strategies that read each factor, by factor key."""
    service.ensure_strategies(db)
    found: dict[str, list[dict]] = {}
    for strategy in db.scalars(select(Strategy).order_by(Strategy.strategy_id)):
        module = service.STRATEGIES.get(strategy.key)
        for key in getattr(module, "FACTORS", []):
            found.setdefault(key, []).append({"strategy_id": str(strategy.strategy_id), "key": strategy.key, "name": strategy.name})
    return found


def registered(db: Session, user: User) -> list[UserFactor]:
    """The factors the investor registered. A database without the table yet answers with none, and the catalog is shown as before."""
    try:
        with db.begin_nested():
            return list(db.scalars(select(UserFactor).where(UserFactor.user_id == user.user_id).order_by(UserFactor.factor_id)))
    except Exception:  # noqa: BLE001
        log.exception("registered factors could not be read")
        return []


def as_factor(row: UserFactor) -> factors.Factor:
    return factors.custom(factors.custom_key(row.formula, row.period), row.name)


def built_with(db: Session, user: User, key: str) -> list[dict]:
    """The investor's own strategies with a rule that names the factor, in any version."""
    found = []
    for strategy in db.scalars(select(Strategy).where(Strategy.owner_user_id == user.user_id).order_by(Strategy.strategy_id)):
        if any(key in [rule.split(">=")[0].split("<=")[0] for rule in (version.params or {}).get("rules", "").split(";")] for version in strategy.versions):
            found.append({"strategy_id": str(strategy.strategy_id), "key": strategy.key, "name": strategy.name})
    return found


def templates() -> list[dict]:
    return [{"formula": key, "name": t.name.replace("{n}", "N"), "group": t.group, "unit": t.unit, "description": t.formula.replace("{n}", "N")} for key, t in factors.TEMPLATES.items()]


@router.get("/factors")
def list_factors(user: User = Depends(current_user), db: Session = Depends(get_db)):
    stats = {s.factor_key: s for s in db.scalars(select(FactorStat))}
    users = users_of(db)
    own = [body(as_factor(row), None, built_with(db, user, factors.custom_key(row.formula, row.period)), row) for row in registered(db, user)]
    return {"factors": [body(f, stats.get(f.key), users.get(f.key, [])) for f in factors.FACTORS] + own,
            # What a new factor may be made of: a formula, and a period within these bounds.
            "templates": templates(), "period_min": factors.PERIOD_MIN, "period_max": factors.PERIOD_MAX, "custom_limit": LIMIT}


class FactorInput(BaseModel):
    name: str = Field(min_length=1, max_length=30, description="팩터의 이름. 내 팩터와 기본 팩터의 이름과 겹칠 수 없다.")
    formula: Literal["roc", "rsi", "ma_gap", "high_near", "vol_ratio", "atr"] = Field(description="계산식. `GET /factors`의 `templates[]`에 있는 것 가운데 하나")
    period: int = Field(ge=factors.PERIOD_MIN, le=factors.PERIOD_MAX, description="계산식의 기간(거래일)")


class FactorUser(BaseModel):
    strategy_id: str
    key: str
    name: str


class FactorRecord(BaseModel):
    key: str = Field(description="전략의 조건에서 이 팩터를 가리키는 키. 계산식과 기간으로 정해진다.")
    name: str
    group: str
    source: str
    formula: str = Field(description="계산식을 풀어 쓴 글")
    unit: str
    kind: str
    period: str
    available: str
    strategies: list[FactorUser]
    custom: bool
    definition_version: int | None
    created_at: datetime | None
    stat: dict | None = Field(description="직접 등록한 팩터는 재지 않으므로 null이다")


@router.post("/factors", status_code=201, response_model=FactorRecord)
def register_factor(body_: FactorInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Registers a factor of the investor's own: a formula of the catalog with another period. It can then stand in a rule of a built strategy."""
    name, key = body_.name.strip(), factors.custom_key(body_.formula, body_.period)
    if not name:
        raise ApiError(422, "invalid_input", "name")
    own = registered(db, user)
    if name in {f.name for f in factors.FACTORS} | {row.name for row in own}:
        raise ApiError(409, "factor_name_taken", "name")
    if any(factors.custom_key(row.formula, row.period) == key for row in own):
        raise ApiError(409, "factor_exists", "period")
    if len(own) >= LIMIT:
        raise ApiError(409, "factor_limit", None, detail=str(LIMIT))
    row = UserFactor(user_id=user.user_id, name=name, formula=body_.formula, period=body_.period)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:  # two requests at once: the second finds the name or the formula taken
        db.rollback()
        raise ApiError(409, "factor_name_taken", "name") from None
    audit.record(db, action="factor.register", outcome="succeeded", user_id=user.user_id, target_type="factor", target_id=key, changes={"name": [None, name]})
    db.commit()
    return body(as_factor(row), None, [], row)


@router.delete("/factors/{key}", status_code=204)
def remove_factor(key: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Removes a factor the investor registered. One that a strategy of theirs uses stays."""
    if key in factors.BY_KEY:
        raise ApiError(409, "factor_built_in", "key")
    row = next((r for r in registered(db, user) if factors.custom_key(r.formula, r.period) == key), None)
    if not row:
        raise ApiError(404, "factor_not_found", "key")
    if built_with(db, user, key):
        raise ApiError(409, "factor_in_use", "key")
    audit.record(db, action="factor.remove", outcome="succeeded", user_id=user.user_id, target_type="factor", target_id=key, changes={"name": [row.name, None]})
    db.delete(row)
    db.commit()
    return Response(status_code=204)


@router.get("/factors/{key}")
def read_factor(key: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    factor = factors.BY_KEY.get(key)
    if factor:
        return body(factor, db.get(FactorStat, key), users_of(db).get(key, []))
    row = next((r for r in registered(db, user) if factors.custom_key(r.formula, r.period) == key), None)
    if not row:
        raise ApiError(404, "factor_not_found", "key")
    return body(as_factor(row), None, built_with(db, user, key), row)
