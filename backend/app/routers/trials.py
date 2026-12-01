"""Trials of rule combinations: asked for, read back, and a combination that held up turned into a strategy."""
from datetime import date, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..auth import current_user
from ..backtest import engine, trials
from ..db import get_db
from ..errors import ApiError
from ..models import ComboTrial, Strategy, User
from ..strategy import composed
from . import strategies
from .strategies import RuleInput, Universe

router = APIRouter()
# A trial reads every stock twice for every combination, so its list of stocks is shorter than a backtest's.
MAX_SYMBOLS = 300


class ExitInput(BaseModel):
    hold_days: int = Field(default=0, ge=0, le=20, description="0이면 그날 청산하는 단타, 그보다 크면 그 거래일만큼 들고 가는 스윙")


class TrialInput(BaseModel):
    entries: list[list[RuleInput]] = Field(min_length=1, max_length=6, description="진입 규칙의 후보. 후보 하나는 전날까지 모두 만족해야 하는 조건의 묶음이다.")
    exits: list[ExitInput] = Field(min_length=1, max_length=4, description="청산 규칙의 후보")
    high_days: int = Field(default=20, ge=1, le=120, description="넘어야 할 선: 이만큼의 날의 최고가")
    select_start: date = Field(description="고른 기간의 첫날")
    select_end: date
    check_start: date = Field(description="확인 기간의 첫날. 고른 기간이 끝난 뒤여야 한다.")
    check_end: date
    universe: Universe
    account: dict = Field(default={}, description="백테스트와 같은 가상 계좌. 비우면 기본값이다.")


class PeriodResult(BaseModel):
    trades: int | None
    net_pnl_krw: float | None = None
    return_pct: float | None = None
    max_drawdown_pct: float | None = None
    profit_factor: float | None = None
    win_rate_pct: float | None = None


class Combination(BaseModel):
    index: int
    rules: str = Field(description="조립 전략의 규칙 글. `cond.trend_up;u.roc.7>=1`")
    description: str
    hold_days: int
    select: PeriodResult
    check: PeriodResult
    reason: str | None = Field(description="전략으로 등록할 수 없는 첫 사유. `select_loss`, `check_loss`, `drawdown`, `few_trades` 가운데 하나이고 없으면 null")
    strategy_id: str | None = Field(description="이 조합으로 등록한 전략")


class Trial(BaseModel):
    trial_id: str
    status: str = Field(description="`queued`, `running`, `succeeded`, `failed`")
    progress_pct: int
    error: str | None
    high_days: int
    select_start: date
    select_end: date
    check_start: date
    check_end: date
    universe: dict = Field(description="`kind`, `name`, `symbol_count`")
    combination_count: int
    passed_count: int | None = Field(description="사유가 없는 조합의 수. 끝나기 전에는 null")
    limits: dict = Field(description="`max_drawdown_pct`, `min_trades`")
    combinations: list[Combination]
    created_at: datetime
    finished_at: datetime | None


class TrialList(BaseModel):
    trials: list[Trial]


class RegisterInput(BaseModel):
    index: int = Field(ge=0, description="등록할 조합의 `index`")
    name: str = Field(min_length=1, max_length=40, description="전략의 이름")


def trial_body(db: Session, user: User, trial: ComboTrial) -> dict:
    request, own = trial.request, strategies.own_factors(db, user)
    rows = [{**row, "strategy_id": str(row["strategy_id"]) if row.get("strategy_id") else None, "description": strategies.describe_rules(composed.parse(row["rules"]), request["high_days"], own)}
            for row in trial.results or []]
    return {"trial_id": str(trial.trial_id), "status": trial.status, "progress_pct": trial.progress_pct, "error": trial.error, "high_days": request["high_days"],
            "select_start": request["select"][0], "select_end": request["select"][1], "check_start": request["check"][0], "check_end": request["check"][1],
            "universe": {"kind": request["universe"]["kind"], "name": request["universe"].get("name"), "symbol_count": len(request["universe"]["symbols"])},
            "combination_count": len(request["entries"]) * len(request["exits"]), "passed_count": sum(row["reason"] is None for row in rows) if trial.status == "succeeded" else None,
            "limits": {"max_drawdown_pct": trials.MAX_DRAWDOWN_PCT, "min_trades": trials.MIN_TRADES}, "combinations": rows, "created_at": trial.created_at, "finished_at": trial.finished_at}


def own_trial(db: Session, user: User, trial_id: str) -> ComboTrial:
    trial = db.get(ComboTrial, int(trial_id)) if trial_id.isdigit() else None
    if not trial or trial.user_id != user.user_id:
        raise ApiError(404, "trial_not_found", "trial_id")
    return trial


@router.post("/combination-trials", status_code=202, response_model=Trial)
def request_trial(body: TrialInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Asks for a trial. It answers at once and the server runs it behind."""
    if len(body.entries) * len(body.exits) > trials.MAX_COMBINATIONS:
        raise ApiError(422, "too_many_combinations", "entries", detail=str(trials.MAX_COMBINATIONS))
    if body.select_start > body.select_end or body.check_start > body.check_end or body.check_end > date.today():
        raise ApiError(422, "invalid_period", "check_end")
    if body.check_start <= body.select_end:
        # The checking period has to be days the choice never saw.
        raise ApiError(422, "periods_overlap", "check_start")
    try:
        entries = [";".join(composed.rule_text(r.factor, r.op, r.value if r.op else None) for r in rules) for rules in body.entries]
        for text in entries:
            for exit_ in body.exits:
                composed.Params(rules=text, high_days=body.high_days, hold_days=exit_.hold_days).check()
    except ValueError as error:
        raise ApiError(422, "invalid_rules", "entries", detail=str(error)) from None
    if len(set(entries)) != len(entries) or len({e.hold_days for e in body.exits}) != len(body.exits):
        raise ApiError(422, "duplicate_rule", "entries")
    universe = strategies.resolve_universe(db, user, body.universe)
    if len(universe["symbols"]) > MAX_SYMBOLS:
        raise ApiError(422, "universe_too_large", "universe", detail=str(MAX_SYMBOLS))
    try:
        account = engine.Account(**{**engine.Account().__dict__, **{k: float(v) for k, v in body.account.items()}})
        account = engine.Account(**{**account.__dict__, "max_positions": int(account.max_positions)})
    except (TypeError, ValueError):
        raise ApiError(422, "invalid_account", "account") from None
    if account.budget_krw <= 0 or account.max_order_krw <= 0 or account.max_positions < 1:
        raise ApiError(422, "invalid_account", "account")
    if db.scalar(select(func.count()).select_from(ComboTrial).where(ComboTrial.status.in_(("queued", "running")))):
        raise ApiError(409, "trial_running", None, retryable=True)
    trial = ComboTrial(user_id=user.user_id, request={"entries": entries, "exits": [{"hold_days": e.hold_days} for e in body.exits], "high_days": body.high_days,
                                                      "select": [body.select_start.isoformat(), body.select_end.isoformat()], "check": [body.check_start.isoformat(), body.check_end.isoformat()],
                                                      "universe": universe, "account": account.__dict__})
    db.add(trial)
    db.commit()
    trials.start(trial.trial_id)
    return trial_body(db, user, trial)


@router.get("/combination-trials", response_model=TrialList)
def list_trials(user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = db.scalars(select(ComboTrial).where(ComboTrial.user_id == user.user_id).order_by(ComboTrial.trial_id.desc()).limit(20)).all()
    return {"trials": [trial_body(db, user, t) for t in found]}


@router.get("/combination-trials/{trial_id}", response_model=Trial)
def read_trial(trial_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return trial_body(db, user, own_trial(db, user, trial_id))


@router.post("/combination-trials/{trial_id}/strategies", status_code=201, response_model=strategies.Built)
def register_combination(trial_id: str, body: RegisterInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Turns a combination that held up into a strategy of the investor's own, with one untested version."""
    trial = own_trial(db, user, trial_id)
    row = next((r for r in trial.results or [] if r["index"] == body.index), None)
    if trial.status != "succeeded" or not row:
        raise ApiError(404, "combination_not_found", "index")
    if row["reason"]:
        raise ApiError(409, "combination_not_passed", "index", detail=row["reason"])
    if row.get("strategy_id"):
        raise ApiError(409, "combination_registered", "index", detail=str(row["strategy_id"]))
    name = body.name.strip()
    if not name:
        raise ApiError(422, "invalid_input", "name")
    if db.scalar(select(Strategy).where(Strategy.name == name, Strategy.owner_user_id.is_(None) | (Strategy.owner_user_id == user.user_id))):
        raise ApiError(409, "strategy_name_taken", "name")
    params = composed.Params(rules=row["rules"], high_days=trial.request["high_days"], hold_days=row["hold_days"])
    made, version = strategies.store_built(db, user, name, params, f"규칙 조합 시험 {trial.trial_id}의 {body.index + 1}번 조합")
    row["strategy_id"] = made.strategy_id
    flag_modified(trial, "results")
    db.commit()
    return {"strategy_id": str(made.strategy_id), "key": made.key, "name": made.name, "description": made.description, "version_id": str(version.version_id)}
