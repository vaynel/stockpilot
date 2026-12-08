"""Stores backtests: the request, the progress, the trades, and the verdict against the criteria."""
import threading
from dataclasses import fields
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import now
from ..db import session_factory
from ..models import BacktestRun, BacktestTrade, Strategy, StrategyVersion, SupplyLeader
from ..market import instruments, investors
from ..strategy import composed, private_modules
from . import engine

# What a version has to show before it may trade. The investor can ask for stricter numbers on a run.
CRITERIA = {"min_trades": 30, "min_return_pct": 0.0, "min_profit_factor": 1.1, "max_drawdown_pct": 10.0}
# MyFin made the list of supply leaders at 09:30 each day. A signal may use it from the next minute.
LEADERS_KNOWN_FROM = "09:31"
# Every strategy is a module (app/strategy/__init__.py says where) with KEY, NAME, DESCRIPTION, Params, history_days and find_entry.
class Registry(dict):
    """Strategy modules by key. A strategy the investor put together has a key of its own, composed:<number>, and the rules of composed.py."""

    def __missing__(self, key: str):
        if key.startswith(composed.KEY + ":"):
            return composed
        raise KeyError(key)

    def has(self, key: str) -> bool:
        return key in self or key.startswith(composed.KEY + ":")


STRATEGIES = Registry({module.KEY: module for module in private_modules()})


def ensure_strategies(db: Session) -> None:
    """Every strategy in the code has a row and a first version with the default numbers."""
    for key, spec in STRATEGIES.items():
        strategy = db.scalar(select(Strategy).where(Strategy.key == key))
        if not strategy:
            strategy = Strategy(key=key, name=spec.NAME, description=spec.DESCRIPTION)
            strategy.versions.append(StrategyVersion(version_no=1, params=spec.Params().to_json(), note="기본값으로 만든 첫 버전"))
            db.add(strategy)
    db.commit()


def clean_params(key: str, given: dict) -> dict:
    """The numbers of a new version: the defaults with the given ones laid over. Unknown names and wrong types raise ValueError."""
    kind = STRATEGIES[key].Params
    known = {f.name: f.type for f in fields(kind)}
    extra = set(given) - set(known)
    if extra:
        raise ValueError("unknown: " + ", ".join(sorted(extra)))
    cast = {name: (str(value) if known[name] is str else known[name](value)) for name, value in given.items()}
    params = kind(**cast)
    params.check()
    return params.to_json()


def judge(metrics: dict, criteria: dict) -> tuple[str, list[dict]]:
    factor = metrics.get("profit_factor")
    rows = [
        {"name": "min_trades", "required": criteria["min_trades"], "measured": metrics.get("trades", 0), "passed": metrics.get("trades", 0) >= criteria["min_trades"]},
        {"name": "min_return_pct", "required": criteria["min_return_pct"], "measured": metrics.get("return_pct"), "passed": (metrics.get("return_pct") or -1e9) > criteria["min_return_pct"]},
        # No losing trade at all leaves the factor undefined. That passes only with enough trades, which the first row checks.
        {"name": "min_profit_factor", "required": criteria["min_profit_factor"], "measured": factor,
         "passed": metrics.get("trades", 0) > 0 and (factor is None and (metrics.get("net_pnl_krw") or 0) > 0 or (factor or 0) >= criteria["min_profit_factor"])},
        {"name": "max_drawdown_pct", "required": criteria["max_drawdown_pct"], "measured": metrics.get("max_drawdown_pct"),
         "passed": metrics.get("trades", 0) > 0 and (metrics.get("max_drawdown_pct") or 0) <= criteria["max_drawdown_pct"]},
    ]
    return ("passed" if all(r["passed"] for r in rows) else "failed"), rows


def execute(run_id: int) -> None:
    """Runs one stored request to its end. A failure is stored on the run and does not raise."""
    with session_factory()() as db:
        run = db.get(BacktestRun, run_id)
        version = db.get(StrategyVersion, run.version_id)
        strategy = db.get(Strategy, version.strategy_id)
        run.status = "running"
        db.commit()
        try:
            module = STRATEGIES[strategy.key]
            params = module.Params(**version.params)
            account = engine.Account(**run.account)
            allowed, known_from = None, "09:00"
            if run.supply_filter:
                leaders = set(db.execute(select(SupplyLeader.trade_date, SupplyLeader.symbol).where(SupplyLeader.trade_date.between(run.start_date, run.end_date))).all())
                allowed = lambda day, symbol: (day, symbol) in leaders  # noqa: E731
                known_from = LEADERS_KNOWN_FROM

            def progress(done: int, total: int) -> None:
                percent = done * 100 // total
                if percent >= run.progress_pct + 5:
                    run.progress_pct = percent
                    db.commit()

            # Rate products are left out, as the planner leaves them out of live trading. Stock-only rules also skip ETFs.
            rate = instruments.rate_products(db, run.universe["symbols"])
            skip_etfs = instruments.etf_products(db, run.universe["symbols"]) if getattr(module, "STOCK_ONLY", False) else set()
            result = engine.run([s for s in run.universe["symbols"] if s not in rate and s not in skip_etfs], run.start_date, run.end_date, params, account, allowed, progress, strategy=module, allowed_from=known_from, flows=lambda symbol: investors.flows(db, symbol), flows_mkrw=lambda symbol: investors.flows_mkrw(db, symbol))
            run.metrics = {**result.metrics(account), "excluded": {"rate_product": len(rate)}}
            run.verdict, run.verdict_detail = judge(run.metrics, run.criteria)
            run.trades = [BacktestTrade(seq=n, trade_date=t.day, symbol=t.symbol, signal_at=t.signal_at, entry_at=t.entry_at, exit_at=t.exit_at, exit_date=t.exit_day if t.exit_day != t.day else None, entry_price_krw=t.entry_price,
                                        exit_price_krw=t.exit_price, qty=t.qty, stop_pct=t.stop_pct, trail_pct=t.trail_pct, exit_reason=t.exit_reason, net_pnl_krw=t.net_pnl_krw,
                                        return_pct=t.return_pct) for n, t in enumerate(result.trades, 1)]
            run.status, run.progress_pct, run.error = "succeeded", 100, None
            if run.purpose == "formal":
                version.status = run.verdict
        except Exception as error:  # noqa: BLE001  a broken run must not take the server down
            db.rollback()
            run = db.get(BacktestRun, run_id)
            run.status, run.error = "failed", f"{type(error).__name__}: {error}"[:300]
        run.finished_at = now()
        db.commit()


def start(run_id: int) -> None:
    """Runs in a thread of the API process. A run takes about a minute per hundred stocks and year."""
    threading.Thread(target=execute, args=(run_id,), daemon=True, name=f"backtest-{run_id}").start()


def abandon_unfinished(db: Session) -> None:
    """Runs that were going when the server stopped can not finish. They are marked failed at the next start."""
    for run in db.scalars(select(BacktestRun).where(BacktestRun.status.in_(("queued", "running")))):
        run.status, run.error, run.finished_at = "failed", "server restarted during the run", now()
    db.commit()


def leader_range(db: Session) -> tuple[date | None, date | None]:
    from sqlalchemy import func

    return db.execute(select(func.min(SupplyLeader.trade_date), func.max(SupplyLeader.trade_date))).one()
