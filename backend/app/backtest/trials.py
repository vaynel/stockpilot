"""Trials of rule combinations: every entry set with every exit, over a chosen period and a later period that checks it.

A combination is a composed strategy (app/strategy/composed.py): its entry rules, and how long it holds. Each one is
run by the backtest engine twice, once over the period the investor chose and once over the checking period. A
combination that looks good only on the chosen period was fitted to it, and the checking period shows that.
"""
import threading
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import now
from ..db import session_factory
from ..models import ComboTrial
from ..strategy import composed
from . import engine

# The limits a combination has to stay within. The first reason that holds is the one shown.
MAX_DRAWDOWN_PCT = 3.0
MIN_TRADES = 10
MAX_COMBINATIONS = 12
REASONS = ("select_loss", "check_loss", "drawdown", "few_trades")
KEPT = ("trades", "net_pnl_krw", "return_pct", "max_drawdown_pct", "profit_factor", "win_rate_pct")


def reason_of(select_: dict, check: dict) -> str | None:
    """Why a combination may not become a strategy, or nothing. Asked in this order: a loss on the chosen period, a loss
    on the checking period, a drawdown beyond the limit on either, too few trades on the chosen period."""
    if (select_.get("net_pnl_krw") or 0) < 0:
        return "select_loss"
    if (check.get("net_pnl_krw") or 0) < 0:
        return "check_loss"
    if max(select_.get("max_drawdown_pct") or 0, check.get("max_drawdown_pct") or 0) > MAX_DRAWDOWN_PCT:
        return "drawdown"
    if (select_.get("trades") or 0) < MIN_TRADES:
        return "few_trades"
    return None


def combinations(request: dict) -> list[composed.Params]:
    """Every entry set with every exit, in the order asked."""
    return [composed.Params(rules=rules, high_days=request["high_days"], hold_days=exit_["hold_days"]) for rules in request["entries"] for exit_ in request["exits"]]


def measured(symbols: list[str], period: list[str], params: composed.Params, account: engine.Account) -> dict:
    result = engine.run(symbols, date.fromisoformat(period[0]), date.fromisoformat(period[1]), params, account, strategy=composed)
    metrics = result.metrics(account)
    return {name: metrics.get(name) for name in KEPT}


def execute(trial_id: int) -> None:
    """Runs one stored trial to its end. A failure is stored on the trial and does not raise."""
    with session_factory()() as db:
        trial = db.get(ComboTrial, trial_id)
        trial.status = "running"
        db.commit()
        try:
            request = trial.request
            account = engine.Account(**request["account"])
            rows, combos = [], combinations(request)
            for index, params in enumerate(combos):
                chosen = measured(request["universe"]["symbols"], request["select"], params, account)
                trial.progress_pct = (2 * index + 1) * 100 // (2 * len(combos))
                db.commit()
                check = measured(request["universe"]["symbols"], request["check"], params, account)
                rows.append({"index": index, "rules": params.rules, "hold_days": params.hold_days, "select": chosen, "check": check, "reason": reason_of(chosen, check), "strategy_id": None})
                trial.progress_pct = (2 * index + 2) * 100 // (2 * len(combos))
                db.commit()
            trial.results, trial.status, trial.progress_pct, trial.error = rows, "succeeded", 100, None
        except Exception as error:  # noqa: BLE001  a broken trial must not take the server down
            db.rollback()
            trial = db.get(ComboTrial, trial_id)
            trial.status, trial.error = "failed", f"{type(error).__name__}: {error}"[:300]
        trial.finished_at = now()
        db.commit()


def start(trial_id: int) -> None:
    """Runs in a thread of the API process, as a backtest does."""
    threading.Thread(target=execute, args=(trial_id,), daemon=True, name=f"combo-trial-{trial_id}").start()


def abandon_unfinished(db: Session) -> None:
    """Trials that were going when the server stopped can not finish. They are marked failed at the next start."""
    for trial in db.scalars(select(ComboTrial).where(ComboTrial.status.in_(("queued", "running")))):
        trial.status, trial.error, trial.finished_at = "failed", "server restarted during the trial", now()
    db.commit()
