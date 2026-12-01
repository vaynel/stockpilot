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
from ..market import bars
from ..models import Account, BacktestRun, MyfinRule, Stock, Strategy, StrategyVersion, TradePlan, User, WatchGroup, WatchItem
from . import settings

router = APIRouter()
MAX_SYMBOLS = 300
# The two wide universes are lists the server makes itself, so they may be longer than a list sent by hand.
MAX_WIDE = 3000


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


def performance(db: Session, user: User, strategy: Strategy) -> dict:
    """Two numbers beside a rule: what the backtest expects of it, and what its real trades made.

    The backtest is the best version by its newest finished run, formal runs before research ones. The real result is
    every closed plan of the investor's accounts that a version of the strategy made.
    """
    ids = [v.version_id for v in strategy.versions]
    numbers = {v.version_id: v.version_no for v in strategy.versions}
    newest: dict[int, BacktestRun] = {}
    for run in db.scalars(select(BacktestRun).where(BacktestRun.user_id == user.user_id, BacktestRun.version_id.in_(ids or [0]), BacktestRun.status == "succeeded")
                          .order_by(BacktestRun.purpose.desc(), BacktestRun.run_id)):  # research before formal, older before newer: the last one written stays
        newest[run.version_id] = run
    best = max(newest.values(), key=lambda r: (r.metrics or {}).get("return_pct", -1e9), default=None)
    accounts = db.scalars(select(Account.account_id).where(Account.user_id == user.user_id)).all()
    plans = db.scalars(select(TradePlan).where(TradePlan.account_id.in_(accounts or [0]), TradePlan.version_id.in_(ids or [0]), TradePlan.state == "closed", TradePlan.bought_krw > 0)).all()
    bought, net = sum((p.bought_krw for p in plans), 0), sum((p.sold_krw - p.bought_krw for p in plans), 0)
    return {"backtest": {"run_id": str(best.run_id), "version_no": numbers[best.version_id], "purpose": best.purpose, "verdict": best.verdict, "trades": (best.metrics or {}).get("trades", 0),
                         "return_pct": (best.metrics or {}).get("return_pct"), "profit_factor": (best.metrics or {}).get("profit_factor"),
                         "max_drawdown_pct": (best.metrics or {}).get("max_drawdown_pct"), "start_date": best.start_date, "end_date": best.end_date} if best else None,
            # Before fees and tax: a plan knows what it paid and what it got.
            "real": {"trades": len(plans), "net_pnl_krw": net, "return_pct": round(float(net) / float(bought) * 100, 2) if bought else None}}


@router.get("/myfin-rules")
def myfin_rules(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The rules MyFin validated, passed ones first. Reference only."""
    order = {"PASSED": 0, "FAILED": 1, "PENDING": 2}
    found = sorted(db.scalars(select(MyfinRule)), key=lambda r: (order.get(r.validation_status, 3), -(r.profit_factor or 0)))
    return {"rules": [{"rule_key": r.rule_key, "name": r.name, "timeframe": r.timeframe, "lifecycle": r.lifecycle, "validation_status": r.validation_status, "description": r.description,
                       "definition": r.definition, "sample_size": r.sample_size, "profit_factor": r.profit_factor, "mdd_pct": r.mdd_pct, "avg_return_pct": r.avg_return_pct,
                       "stress_return_pct": r.stress_return_pct, "window_start": r.window_start, "window_end": r.window_end,
                       "ticker_count": (r.metrics or {}).get("ticker_count"), "benchmark": (r.metrics or {}).get("benchmark"), "without_top_ticker_pf": (r.metrics or {}).get("without_top_ticker_pf"),
                       "real_trades": r.real_trades, "real_net_pnl_krw": r.real_net_pnl_krw, "real_avg_return_pct": r.real_avg_return_pct} for r in found]}


@router.get("/strategies")
def list_strategies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.ensure_strategies(db)
    first, last = service.leader_range(db)
    found = db.scalars(select(Strategy).order_by(Strategy.strategy_id)).all()
    return {"strategies": [{"strategy_id": str(s.strategy_id), "key": s.key, "name": s.name, "description": s.description, **performance(db, user, s),
                            "versions": [{"version_id": str(v.version_id), "version_no": v.version_no, "status": v.status, "note": v.note, "params": v.params, "created_at": v.created_at}
                                         for v in s.versions]} for s in found],
            "criteria": settings.criteria_of(db, user), "account": engine.Account().__dict__, "supply_filter_from": first, "supply_filter_to": last,
            # How many stocks have minute bars: the size of the widest universe of a backtest.
            "bar_symbol_count": len(bars.symbols(date.today()))}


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
    kind: str  # watch_group | watch_all | bars_all | symbols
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
    elif body.universe.kind == "watch_all":
        # Every stock of every watch group of the investor.
        found = db.scalars(select(WatchItem.symbol).join(WatchGroup, WatchGroup.group_id == WatchItem.group_id).where(WatchGroup.user_id == user.user_id)).all()
        universe = {"kind": "watch_all", "name": "관심종목 전체", "symbols": sorted(set(found))}
    elif body.universe.kind == "bars_all":
        # Every stock that has minute bars: the widest list a backtest can run on.
        universe = {"kind": "bars_all", "name": "분봉이 있는 전체 종목", "symbols": bars.symbols(date.today())}
    elif body.universe.kind == "symbols":
        universe = {"kind": "symbols", "symbols": sorted(set(body.universe.symbols))}
    else:
        raise ApiError(422, "invalid_universe", "universe")
    if not universe["symbols"] or len(universe["symbols"]) > (MAX_WIDE if universe["kind"] in ("watch_all", "bars_all") else MAX_SYMBOLS):
        raise ApiError(422, "universe_empty" if not universe["symbols"] else "universe_too_large", "universe")
    try:
        account = engine.Account(**{**engine.Account().__dict__, **{k: float(v) for k, v in body.account.items()}})
        account = engine.Account(**{**account.__dict__, "max_positions": int(account.max_positions)})
        criteria = {**settings.criteria_of(db, user), **{k: float(body.criteria[k]) for k in body.criteria if k in service.CRITERIA}}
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
