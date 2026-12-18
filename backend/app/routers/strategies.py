"""Strategies, their versions and backtests."""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, load_only

from .. import audit
from ..auth import current_user
from ..backtest import engine, service
from ..db import get_db
from ..errors import ApiError
from ..import_myfin_rules import REAL_BOUGHT_KEY
from ..market import bars
from ..models import Account, BacktestRun, MyfinRule, Stock, Strategy, StrategyAssignment, StrategyVersion, TradePlan, User, WatchGroup, WatchItem
from ..strategy import composed, myfin_screens
from . import factors as registered_factors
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


def _latest_runs(db: Session, user_id: int) -> dict[int, dict[int, BacktestRun]]:
    """Newest successful formal run per version, falling back to research for the strategy summary."""
    runs = (
        select(
            func.coalesce(func.max(BacktestRun.run_id).filter(BacktestRun.purpose == "formal"),
                          func.max(BacktestRun.run_id)).label("run_id"),
            # Preserve the old tie order for equal returns: first research run, then first formal run.
            func.min(BacktestRun.run_id).filter(BacktestRun.purpose == "research").label("first_research"),
            func.min(BacktestRun.run_id).label("first_run"),
        )
        .where(BacktestRun.user_id == user_id, BacktestRun.status == "succeeded")
        .group_by(BacktestRun.version_id).subquery()
    )
    query = (
        select(StrategyVersion.strategy_id, BacktestRun)
        .join(runs, runs.c.run_id == BacktestRun.run_id)
        .join(StrategyVersion, StrategyVersion.version_id == BacktestRun.version_id)
        .options(load_only(BacktestRun.version_id, BacktestRun.purpose, BacktestRun.created_at, BacktestRun.start_date,
                           BacktestRun.end_date, BacktestRun.metrics, BacktestRun.verdict))
        .order_by(runs.c.first_research, runs.c.first_run)
    )
    result = defaultdict(dict)
    for strategy_id, run in db.execute(query):
        result[strategy_id][run.version_id] = run
    return result


def _run_summary(run: BacktestRun, *, missing_trades: int | None = None) -> dict:
    metrics = run.metrics or {}
    return {"run_id": str(run.run_id), "start_date": run.start_date, "end_date": run.end_date,
            "trades": metrics.get("trades", missing_trades), "return_pct": metrics.get("return_pct"),
            "profit_factor": metrics.get("profit_factor"), "max_drawdown_pct": metrics.get("max_drawdown_pct"),
            "verdict": run.verdict}


def _real(trades: int, bought: Decimal | int, net: Decimal | int) -> dict:
    # Before fees and tax, as in the strategy total.
    return {"trades": trades, "net_pnl_krw": net,
            "return_pct": round(float(net) / float(bought) * 100, 2) if bought else None}


def _version_results(db: Session, user_id: int) -> dict[int, dict]:
    query = (
        select(TradePlan.version_id, func.count(), func.sum(TradePlan.bought_krw),
               func.sum(TradePlan.sold_krw - TradePlan.bought_krw))
        .join(Account, Account.account_id == TradePlan.account_id)
        .where(Account.user_id == user_id, TradePlan.version_id.is_not(None),
               TradePlan.state == "closed", TradePlan.bought_krw > 0)
        .group_by(TradePlan.version_id)
    )
    return {vid: {"bought_krw": bought, **_real(count, bought, net)} for vid, count, bought, net in db.execute(query)}


def _performance(strategy: Strategy, runs: dict[int, BacktestRun], results: dict[int, dict]) -> dict:
    def score(run: BacktestRun) -> float:
        value = (run.metrics or {}).get("return_pct")
        return value if value is not None else -1e9

    versions = []
    trades = bought = net = 0
    best = max(runs.values(), key=score, default=None)
    backtest = None
    for v in strategy.versions:
        run = runs.get(v.version_id)
        if run and run is best:
            backtest = {**_run_summary(run, missing_trades=0), "version_no": v.version_no, "purpose": run.purpose}
        formal = {**_run_summary(run), "created_at": run.created_at} if run and run.purpose == "formal" else None
        real = results.get(v.version_id)
        if real:
            trades += real["trades"]
            bought += real["bought_krw"]
            net += real["net_pnl_krw"]
        versions.append({"version_id": str(v.version_id), "version_no": v.version_no, "status": v.status,
                         "note": v.note, "params": v.params, "created_at": v.created_at, "latest_formal": formal, "real": real})
    return {"backtest": backtest, "real": _real(trades, bought, net), "versions": versions}


def _myfin_bought(rule: MyfinRule) -> Decimal | None:
    # The average trade return and total P/L cannot recover the purchase amount.
    value = (rule.metrics or {}).get(REAL_BOUGHT_KEY)
    if not rule.real_trades or value is None:
        return None
    try:
        bought = Decimal(str(value))
    except InvalidOperation:
        return None
    return bought if bought.is_finite() and bought > 0 else None


@router.get("/myfin-rules")
def myfin_rules(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The rules MyFin validated, passed ones first. Reference only."""
    order = {"PASSED": 0, "FAILED": 1, "PENDING": 2}
    found = sorted(db.scalars(select(MyfinRule)), key=lambda r: (order.get(r.validation_status, 3), -(r.profit_factor or 0)))
    screens, moved = myfin_screens()
    return {"rules": [{"rule_key": r.rule_key, "name": r.name, "screen": screens.get(r.rule_key), "moved_to": moved.get(r.rule_key), "timeframe": r.timeframe, "lifecycle": r.lifecycle, "validation_status": r.validation_status, "description": r.description,
                       "definition": r.definition, "sample_size": r.sample_size, "profit_factor": r.profit_factor, "mdd_pct": r.mdd_pct, "avg_return_pct": r.avg_return_pct,
                       "stress_return_pct": r.stress_return_pct, "window_start": r.window_start, "window_end": r.window_end,
                       "ticker_count": (r.metrics or {}).get("ticker_count"), "benchmark": (r.metrics or {}).get("benchmark"), "without_top_ticker_pf": (r.metrics or {}).get("without_top_ticker_pf"),
                       "real_trades": r.real_trades, "real_bought_krw": _myfin_bought(r),
                       "real_net_pnl_krw": r.real_net_pnl_krw, "real_avg_return_pct": r.real_avg_return_pct} for r in found]}


@router.get("/strategies")
def list_strategies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = (select(Strategy).options(joinedload(Strategy.versions))
             .where(Strategy.owner_user_id.is_(None) | (Strategy.owner_user_id == user.user_id))
             .order_by(Strategy.strategy_id))
    found = db.scalars(query).unique().all()
    if service.STRATEGIES.keys() - {s.key for s in found}:
        service.ensure_strategies(db)
        found = db.scalars(query).unique().all()
    first, last = service.leader_range(db)
    runs = _latest_runs(db, user.user_id)
    results = _version_results(db, user.user_id)
    return {"strategies": [{"strategy_id": str(s.strategy_id), "key": s.key, "built": s.owner_user_id is not None, "name": s.name, "description": s.description, "archive": archive_body(s),
                            # How the screens describe the rules: {"entry", "art", "fields"}. None when the server has no module of them.
                            "screen": getattr(service.STRATEGIES.get(s.key), "SCREEN", None),
                            **_performance(s, runs.get(s.strategy_id, {}), results)} for s in found],
            "criteria": settings.criteria_of(db, user), "account": engine.Account().__dict__, "supply_filter_from": first, "supply_filter_to": last,
            # How many stocks have minute bars: the size of the widest universe of a backtest.
            "bar_symbol_count": len(bars.symbols(date.today()))}


class BuilderFactor(BaseModel):
    key: str
    name: str
    group: str = Field(description="가격, 거래량, 모멘텀, 변동성, 추세 가운데 하나")
    kind: str = Field(description="`condition`은 성립하거나 아니거나다. `value`는 기준값과 견준다.")
    formula: str
    unit: str


class BuilderOptions(BaseModel):
    factors: list[BuilderFactor] = Field(description="조건으로 쓸 수 있는 팩터. 종목의 일봉만으로 계산되는 것들이다.")
    max_rules: int
    defaults: dict = Field(description="조립 전략의 기본 숫자")


class RuleInput(BaseModel):
    factor: str = Field(description="팩터의 키")
    op: Literal[">=", "<="] | None = Field(default=None, description="값 팩터에만 쓴다. 조건 팩터에는 보내지 않는다.")
    value: float | None = Field(default=None, description="값 팩터의 기준값")


class BuildInput(BaseModel):
    name: str = Field(min_length=1, max_length=40, description="전략의 이름")
    rules: list[RuleInput] = Field(min_length=1, max_length=composed.MAX_RULES, description="전날까지 모두 만족해야 하는 조건")
    high_days: int = Field(default=20, ge=1, le=120, description="넘어야 할 선: 이만큼의 날의 최고가")
    hold_days: int = Field(default=0, ge=0, le=20, description="0이면 단타, 그보다 크면 그 거래일만큼 들고 가는 스윙")


class Built(BaseModel):
    strategy_id: str
    key: str
    name: str
    description: str
    version_id: str


def describe_rules(rules: list[tuple[str, str | None, float | None]], high_days: int, own: dict | None = None) -> str:
    """The rules in words. `own` holds the investor's registered factors by key, for the names they gave them."""
    known = {key: (own or {}).get(key) or composed.factor_of(key) for key, _, _ in rules}
    parts = [known[key].name + ("" if op is None else (" " + f"{value:g}" + known[key].unit + (" 이상" if op == ">=" else " 이하"))) for key, op, value in rules]
    line = "전날 고가" if high_days == 1 else f"{high_days}일 최고가"
    return "전날까지 " + ", ".join(parts) + "을(를) 모두 만족한 종목이 " + line + "를 넘으면 산다."


def own_factors(db: Session, user: User) -> dict:
    """The investor's registered factors by key."""
    return {f.key: f for f in map(registered_factors.as_factor, registered_factors.registered(db, user))}


@router.get("/strategies/builder", response_model=BuilderOptions)
def builder_options(user: User = Depends(current_user), db: Session = Depends(get_db)):
    # The factors of the catalog, then the ones the investor registered.
    return {"factors": [{"key": f.key, "name": f.name, "group": f.group, "kind": f.kind, "formula": f.formula, "unit": f.unit} for f in [*composed.usable().values(), *own_factors(db, user).values()]],
            "max_rules": composed.MAX_RULES, "defaults": composed.Params().to_json()}


@router.post("/strategies", status_code=201, response_model=Built)
def build_strategy(body: BuildInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A strategy of the investor's own, put together from factors. It starts with one untested version."""
    name = body.name.strip()
    if not name:
        raise ApiError(422, "invalid_input", "name")
    if db.scalar(select(Strategy).where(Strategy.name == name, Strategy.owner_user_id.is_(None) | (Strategy.owner_user_id == user.user_id))):
        raise ApiError(409, "strategy_name_taken", "name")
    try:
        text = ";".join(composed.rule_text(r.factor, r.op, r.value if r.op else None) for r in body.rules)
        params = composed.Params(rules=text, high_days=body.high_days, hold_days=body.hold_days)
        params.check()
    except ValueError as error:
        raise ApiError(422, "invalid_rules", "rules", detail=str(error)) from None
    made, version = store_built(db, user, name, params, "처음 만든 조합")
    db.commit()
    return {"strategy_id": str(made.strategy_id), "key": made.key, "name": made.name, "description": made.description, "version_id": str(version.version_id)}


def store_built(db: Session, user: User, name: str, params: composed.Params, note: str) -> tuple[Strategy, StrategyVersion]:
    """Adds a strategy of the investor's own with its first, untested version. The caller commits."""
    # The key carries the number of the row, which is known only after the row is there.
    made = Strategy(key=f"{composed.KEY}:new:{user.user_id}", name=name, description=describe_rules(composed.parse(params.rules), params.high_days, own_factors(db, user)), owner_user_id=user.user_id)
    db.add(made)
    db.flush()
    made.key = f"{composed.KEY}:{made.strategy_id}"
    version = StrategyVersion(version_no=1, params=params.to_json(), note=note)
    made.versions.append(version)
    db.flush()
    audit.record(db, action="strategy.build", outcome="succeeded", user_id=user.user_id, target_type="strategy", target_id=str(made.strategy_id), changes={"name": [None, name], "rules": [None, params.rules]})
    return made, version


@router.delete("/strategies/{strategy_id}", status_code=204)
def delete_strategy(strategy_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Removes a strategy the investor put together, with its versions and their backtest runs.

    A strategy that trades or has traded stays: an assignment would lose its rule, and a plan would lose the version it
    was made from. A strategy of the code belongs to everyone and is never removed.
    """
    strategy = db.get(Strategy, int(strategy_id)) if strategy_id.isdigit() else None
    if not strategy or strategy.owner_user_id not in (None, user.user_id):
        raise ApiError(404, "strategy_not_found", "strategy_id")
    if strategy.owner_user_id is None:
        raise ApiError(409, "strategy_built_in", "strategy_id")
    ids = [v.version_id for v in strategy.versions] or [0]
    if db.scalar(select(StrategyAssignment.assignment_id).where(StrategyAssignment.version_id.in_(ids)).limit(1)):
        raise ApiError(409, "strategy_assigned", "strategy_id")
    if db.scalar(select(TradePlan.plan_id).where(TradePlan.version_id.in_(ids)).limit(1)):
        raise ApiError(409, "strategy_has_plans", "strategy_id")
    # A run that is still going writes its trades and its verdict when it ends. It has to end first.
    if db.scalar(select(BacktestRun.run_id).where(BacktestRun.version_id.in_(ids), BacktestRun.status.in_(("queued", "running"))).limit(1)):
        raise ApiError(409, "backtest_running", "strategy_id", retryable=True)
    runs = db.scalar(select(func.count()).select_from(BacktestRun).where(BacktestRun.version_id.in_(ids)))
    audit.record(db, action="strategy.delete", outcome="succeeded", user_id=user.user_id, target_type="strategy", target_id=strategy_id,
                 changes={"name": [strategy.name, None], "versions": [len(strategy.versions), 0], "backtest_runs": [runs, 0]})
    # The runs and their trades go with the versions: the database removes them (ON DELETE CASCADE).
    db.delete(strategy)
    db.commit()
    return Response(status_code=204)


ArchiveCategory = Literal["no_alpha", "superseded", "other"]


class ArchiveInput(BaseModel):
    category: ArchiveCategory = Field(description="`no_alpha`: 검증에서 우위가 없었다. `superseded`: 다른 전략이 같은 일을 한다. `other`: 그 밖의 까닭", examples=["no_alpha"])
    reason: str = Field(min_length=1, max_length=2000, description="보관하는 근거. 검증 기간, 거래 수, 수익률처럼 다시 꺼낼 때 볼 수치를 적는다.",
                        examples=["2025-09-01~2026-11-30, 995종목. 거래 99,265건, 거래당 -0.36%. 같은 날 무작위 진입보다 -0.15%p (t -5.5)."])


class ArchiveView(BaseModel):
    strategy_id: str
    archived_at: datetime
    category: ArchiveCategory
    reason: str


def archive_body(strategy: Strategy) -> dict | None:
    if strategy.archived_at is None:
        return None
    return {"archived_at": strategy.archived_at, "category": strategy.archive_category, "reason": strategy.archive_reason}


def visible_strategy(db: Session, user: User, strategy_id: str) -> Strategy:
    """A strategy of the code, which everyone has, or one the investor put together."""
    strategy = db.get(Strategy, int(strategy_id)) if strategy_id.isdigit() else None
    if not strategy or strategy.owner_user_id not in (None, user.user_id):
        raise ApiError(404, "strategy_not_found", "strategy_id")
    return strategy


@router.put("/strategies/{strategy_id}/archive", response_model=ArchiveView)
def archive_strategy(strategy_id: str, body: ArchiveInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Puts a strategy in the archive with its evidence. Sending it again to an archived strategy changes the category and the reason and keeps the time."""
    strategy = visible_strategy(db, user, strategy_id)
    ids = [v.version_id for v in strategy.versions] or [0]
    # A switched-on assignment still trades the strategy. It is switched off first, so archiving never stops a trade by surprise.
    if db.scalar(select(StrategyAssignment.assignment_id).where(StrategyAssignment.version_id.in_(ids), StrategyAssignment.enabled).limit(1)):
        raise ApiError(409, "strategy_in_use", "strategy_id")
    before = archive_body(strategy)
    if strategy.archived_at is None:
        strategy.archived_at = func.now()
    strategy.archive_category, strategy.archive_reason = body.category, body.reason
    audit.record(db, action="strategy.archive", outcome="succeeded", user_id=user.user_id, target_type="strategy", target_id=strategy_id,
                 changes={"archive_category": [before and before["category"], body.category], "archive_reason": [before and before["reason"], body.reason]})
    db.commit()
    db.refresh(strategy)
    return {"strategy_id": str(strategy.strategy_id), **archive_body(strategy)}


@router.delete("/strategies/{strategy_id}/archive", status_code=204)
def unarchive_strategy(strategy_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Takes a strategy out of the archive. Its versions keep their verdicts. A strategy that is not archived is left as it is."""
    strategy = visible_strategy(db, user, strategy_id)
    if strategy.archived_at is not None:
        audit.record(db, action="strategy.unarchive", outcome="succeeded", user_id=user.user_id, target_type="strategy", target_id=strategy_id,
                     changes={"archive_category": [strategy.archive_category, None], "archive_reason": [strategy.archive_reason, None]})
        strategy.archived_at = strategy.archive_category = strategy.archive_reason = None
        db.commit()
    return Response(status_code=204)


class VersionInput(BaseModel):
    params: dict
    note: str = Field(default="", max_length=200)


@router.post("/strategies/{strategy_id}/versions", status_code=201)
def add_version(strategy_id: str, body: VersionInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A new version from changed numbers. It starts untested."""
    strategy = visible_strategy(db, user, strategy_id)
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


def resolve_universe(db: Session, user: User, asked: Universe) -> dict:
    """The stocks a run reads, fixed now: {"kind", "name", "symbols"}. Raises for a list that is unknown, empty or too long."""
    if asked.kind == "watch_group":
        group = db.get(WatchGroup, int(asked.group_id)) if (asked.group_id or "").isdigit() else None
        if not group or group.user_id != user.user_id:
            raise ApiError(404, "group_not_found", "universe")
        universe = {"kind": "watch_group", "group_id": str(group.group_id), "name": group.name, "symbols": sorted(i.symbol for i in group.items)}
    elif asked.kind == "watch_all":
        # Every stock of every watch group of the investor.
        found = db.scalars(select(WatchItem.symbol).join(WatchGroup, WatchGroup.group_id == WatchItem.group_id).where(WatchGroup.user_id == user.user_id)).all()
        universe = {"kind": "watch_all", "name": "관심종목 전체", "symbols": sorted(set(found))}
    elif asked.kind == "bars_all":
        # Every stock that has minute bars: the widest list a backtest can run on.
        universe = {"kind": "bars_all", "name": "분봉이 있는 전체 종목", "symbols": bars.symbols(date.today())}
    elif asked.kind == "symbols":
        universe = {"kind": "symbols", "symbols": sorted(set(asked.symbols))}
    else:
        raise ApiError(422, "invalid_universe", "universe")
    if not universe["symbols"] or len(universe["symbols"]) > (MAX_WIDE if universe["kind"] in ("watch_all", "bars_all") else MAX_SYMBOLS):
        raise ApiError(422, "universe_empty" if not universe["symbols"] else "universe_too_large", "universe")
    return universe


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
    strategy = db.get(Strategy, version.strategy_id)
    if not strategy or strategy.owner_user_id not in (None, user.user_id):
        raise ApiError(404, "version_not_found", "version_id")
    if body.purpose not in ("research", "formal"):
        raise ApiError(422, "invalid_purpose", "purpose")
    if body.start_date > body.end_date or body.end_date > date.today():
        raise ApiError(422, "invalid_period", "end_date")
    universe = resolve_universe(db, user, body.universe)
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
    return run_body(run, version, strategy)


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
