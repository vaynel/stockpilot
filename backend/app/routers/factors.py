"""The catalog of factors with the newest measurement of each."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import factors
from ..auth import current_user
from ..backtest import service
from ..db import get_db
from ..errors import ApiError
from ..models import FactorStat, Strategy, User

router = APIRouter()


def body(factor: factors.Factor, stat: FactorStat | None, users: list[dict]) -> dict:
    fifths = stat.fifths if stat else None
    return {"key": factor.key, "name": factor.name, "group": factor.group, "source": factor.source, "formula": factor.formula, "unit": factor.unit, "kind": factor.kind, "period": factor.period,
            "available": factor.available, "strategies": users,
            # None until the factor was measured. The numbers come from the research stocks only.
            "stat": {"computed_at": stat.computed_at, "start_date": stat.start_date, "end_date": stat.end_date, "symbol_count": stat.symbol_count, "day_count": stat.day_count,
                     "horizon_days": stat.horizon_days, "ic": stat.ic, "ic_ir": stat.ic_ir, "fifths": fifths, "monthly": stat.monthly, "turnover_pct": stat.turnover_pct, "condition": stat.condition,
                     "spread_pct": round(fifths[4] - fifths[0], 3) if fifths and fifths[0] is not None and fifths[4] is not None else None} if stat and stat.day_count else None}


def users_of(db: Session) -> dict[str, list[dict]]:
    """The strategies that read each factor, by factor key."""
    service.ensure_strategies(db)
    found: dict[str, list[dict]] = {}
    for strategy in db.scalars(select(Strategy).order_by(Strategy.strategy_id)):
        for key in factors.USED_BY.get(strategy.key, []):
            found.setdefault(key, []).append({"strategy_id": str(strategy.strategy_id), "key": strategy.key, "name": strategy.name})
    return found


@router.get("/factors")
def list_factors(user: User = Depends(current_user), db: Session = Depends(get_db)):
    stats = {s.factor_key: s for s in db.scalars(select(FactorStat))}
    users = users_of(db)
    return {"factors": [body(f, stats.get(f.key), users.get(f.key, [])) for f in factors.FACTORS]}


@router.get("/factors/{key}")
def read_factor(key: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    factor = factors.BY_KEY.get(key)
    if not factor:
        raise ApiError(404, "factor_not_found", "key")
    return body(factor, db.get(FactorStat, key), users_of(db).get(key, []))
