"""Strategies, their versions and backtests."""
from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import current_user
from ..backtest import engine, service
from ..db import get_db
from ..errors import ApiError
from ..models import BacktestRun, Stock, Strategy, StrategyVersion, User, WatchGroup

router = APIRouter()
MAX_SYMBOLS = 300


def run_body(run: BacktestRun, version: StrategyVersion, strategy: Strategy, names: dict[str, str] | None = None) -> dict:
    body = {"run_id": str(run.run_id), "strategy_key": strategy.key, "strategy_name": strategy.name, "version_id": str(version.version_id), "version_no": version.version_no, "purpose": run.purpose,
            "status": run.status, "progress_pct": run.progress_pct, "error": run.error, "start_date": run.start_date, "end_date": run.end_date,
            "universe": {"kind": run.universe["kind"], "name": run.universe.get("name"), "symbol_count": len(run.universe["symbols"])}, "supply_filter": run.supply_filter,
            "account": run.account, "criteria": run.criteria, "metrics": run.metrics, "verdict": run.verdict, "verdict_detail": run.verdict_detail,
            "created_at": run.created_at, "finished_at": run.finished_at}
    if names is not None:
        body["params"] = version.params
        body["trades"] = [{"seq": t.seq, "trade_date": t.trade_date, "symbol": t.symbol, "name": names.get(t.symbol, t.symbol), "signal_at": t.signal_at, "entry_at": t.entry_at,
                           "exit_at": t.exit_at, "exit_date": t.exit_date or t.trade_date, "entry_price_krw": t.entry_price_krw, "exit_price_krw": t.exit_price_krw, "qty": t.qty, "stop_pct": t.stop_pct, "trail_pct": t.trail_pct,
                           "exit_reason": t.exit_reason, "net_pnl_krw": t.net_pnl_krw, "return_pct": t.return_pct} for t in run.trades]
        days: dict[date, float] = {}
        for t in run.trades:
            # A trade counts on the day it was sold.
            days[t.exit_date or t.trade_date] = days.get(t.exit_date or t.trade_date, 0) + float(t.net_pnl_krw)
        total = 0.0
        body["daily"] = [{"date": d, "net_pnl_krw": round(days[d]), "cumulative_krw": round(total := total + days[d])} for d in sorted(days)]
    return body


@router.get("/strategies")
def list_strategies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.ensure_strategies(db)
    first, last = service.leader_range(db)
    found = db.scalars(select(Strategy).order_by(Strategy.strategy_id)).all()
    return {"strategies": [{"strategy_id": str(s.strategy_id), "key": s.key, "name": s.name, "description": s.description,
                            "versions": [{"version_id": str(v.version_id), "version_no": v.version_no, "status": v.status, "note": v.note, "params": v.params, "created_at": v.created_at}
                                         for v in s.versions]} for s in found],
            "criteria": service.CRITERIA, "account": engine.Account().__dict__, "supply_filter_from": first, "supply_filter_to": last}


class VersionInput(BaseModel):
    params: dict
    note: str = Field(default="", max_length=200)


@router.post("/strategies/{strategy_id}/versions", status_code=201)
def add_version(strategy_id: str, body: VersionInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A new version from changed numbers. It starts untested."""
    strategy = db.get(Strategy, int(strategy_id)) if strategy_id.isdigit() else None
    if not strategy:
        raise ApiError(404, "strategy_not_found", "strategy_id")
    try:
        params = service.clean_params(strategy.key, body.params)
    except (ValueError, TypeError) as error:
        raise ApiError(422, "invalid_params", "params", detail=str(error)[:200]) from None
    # An older version may lack a number that was added later. With the defaults laid under it, it is compared like the others.
    same = next((v for v in strategy.versions if service.clean_params(strategy.key, v.params) == params), None)
    if same:
        raise ApiError(409, "version_exists", "params", detail=str(same.version_no))
    version = StrategyVersion(version_no=max(v.version_no for v in strategy.versions) + 1, params=params, note=body.note.strip())
    strategy.versions.append(version)
    db.commit()
    return {"version_id": str(version.version_id), "version_no": version.version_no, "status": version.status, "note": version.note, "params": version.params, "created_at": version.created_at}


class Universe(BaseModel):
    kind: str  # watch_group | symbols
    group_id: str | None = None
    symbols: list[str] = []


class BacktestInput(BaseModel):
    version_id: str
    start_date: date
    end_date: date
    universe: Universe
    supply_filter: bool = False
    purpose: str = "research"
    account: dict = {}
    criteria: dict = {}


@router.post("/backtests", status_code=202)
def request_backtest(body: BacktestInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    version = db.get(StrategyVersion, int(body.version_id)) if body.version_id.isdigit() else None
    if not version:
        raise ApiError(404, "version_not_found", "version_id")
    if body.purpose not in ("research", "formal"):
        raise ApiError(422, "invalid_purpose", "purpose")
    if body.start_date > body.end_date or body.end_date > date.today():
        raise ApiError(422, "invalid_period", "end_date")
    if body.universe.kind == "watch_group":
        group = db.get(WatchGroup, int(body.universe.group_id)) if (body.universe.group_id or "").isdigit() else None
        if not group or group.user_id != user.user_id:
            raise ApiError(404, "group_not_found", "universe")
        universe = {"kind": "watch_group", "group_id": str(group.group_id), "name": group.name, "symbols": sorted(i.symbol for i in group.items)}
    elif body.universe.kind == "symbols":
        universe = {"kind": "symbols", "symbols": sorted(set(body.universe.symbols))}
    else:
        raise ApiError(422, "invalid_universe", "universe")
    if not universe["symbols"] or len(universe["symbols"]) > MAX_SYMBOLS:
        raise ApiError(422, "universe_empty" if not universe["symbols"] else "universe_too_large", "universe")
    try:
        account = engine.Account(**{**engine.Account().__dict__, **{k: float(v) for k, v in body.account.items()}})
        account = engine.Account(**{**account.__dict__, "max_positions": int(account.max_positions)})
        criteria = {**service.CRITERIA, **{k: float(body.criteria[k]) for k in body.criteria if k in service.CRITERIA}}
    except (TypeError, ValueError):
        raise ApiError(422, "invalid_account", "account") from None
    if account.budget_krw <= 0 or account.max_order_krw <= 0 or account.max_positions < 1 or set(body.criteria) - set(service.CRITERIA):
        raise ApiError(422, "invalid_account", "account")
    running = db.scalar(select(func.count()).select_from(BacktestRun).where(BacktestRun.status.in_(("queued", "running"))))
    if running:
        raise ApiError(409, "backtest_running", None, retryable=True)
    run = BacktestRun(user_id=user.user_id, version_id=version.version_id, purpose=body.purpose, start_date=body.start_date, end_date=body.end_date, universe=universe,
                      supply_filter=body.supply_filter, account=account.__dict__, criteria=criteria)
    db.add(run)
    db.commit()
    service.start(run.run_id)
    return run_body(run, version, db.get(Strategy, version.strategy_id))


@router.get("/backtests")
def list_backtests(version_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(BacktestRun, StrategyVersion, Strategy).join(StrategyVersion, StrategyVersion.version_id == BacktestRun.version_id).join(Strategy, Strategy.strategy_id == StrategyVersion.strategy_id)
    query = query.where(BacktestRun.user_id == user.user_id)
    if version_id and version_id.isdigit():
        query = query.where(BacktestRun.version_id == int(version_id))
    return {"backtests": [run_body(r, v, s) for r, v, s in db.execute(query.order_by(BacktestRun.run_id.desc()).limit(100))]}


@router.get("/backtests/{run_id}")
def read_backtest(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    run = db.get(BacktestRun, int(run_id)) if run_id.isdigit() else None
    if not run or run.user_id != user.user_id:
        raise ApiError(404, "backtest_not_found", "run_id")
    version = db.get(StrategyVersion, run.version_id)
    names = dict(db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_({t.symbol for t in run.trades} or {""}))).all())
    return run_body(run, version, db.get(Strategy, version.strategy_id), names)
