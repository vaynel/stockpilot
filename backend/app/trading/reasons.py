"""Why an automatic order was made, in a sentence the investor reads in an alert and in the order history.

The sentence is written when the order is decided and kept on the intent: a rule changed later does not rewrite the
reason an order already had.
"""
from sqlalchemy.orm import Session

from ..models import OrderIntent, Strategy, StrategyVersion, TradePlan


def _won(value: float | None) -> str:
    return f"{int(round(value)):,}원" if value else "확인 못 함"


def _pct(value: float) -> str:
    return f"{value:g}%"


def strategy_label(db: Session, plan: TradePlan) -> str:
    """The strategy and version that made the plan, or what the plan protects when nobody's strategy bought it."""
    version = db.get(StrategyVersion, plan.version_id) if plan.version_id else None
    strategy = db.get(Strategy, version.strategy_id) if version else None
    if strategy:
        return f"{strategy.name} v{version.version_no}"
    if plan.profit_guard or plan.close_stop:
        return "직접 산 주식"
    return "직접 만든 계획"


def for_entry(db: Session, plan: TradePlan, how: str, line: float | None = None, minute: str | None = None, score: float | None = None) -> str:
    """Why the plan buys. `how` names the signal: line (a price line crossed), or_breakout, vwap_mom_breakout, auction_close."""
    said = {
        "line": f"{minute + ' ' if minute else ''}기준선 {_won(line)} 돌파",
        "or_breakout": f"장 초반 고가 {_won(line)} 돌파",
        "vwap_mom_breakout": f"VWAP 위 모멘텀 돌파, 기준 {_won(line)}",
        "auction_close": "종가 동시호가 매수" + (f", 점수 {score:.2f}" if score is not None else ""),
    }.get(how, how)
    stop = f", 손절 -{_pct(float(plan.stop_pct))}" if plan.stop_pct and float(plan.stop_pct) > 0 else ""
    return f"{said}{stop} ({strategy_label(db, plan)})"


def for_exit(db: Session, plan: TradePlan, reason: str, level: float | None = None, guard_step: int | None = None) -> str:
    """Why the plan sells. `level` is the price line that was crossed, `guard_step` the profit-guard step (-1 its trailing tier)."""
    avg = float(plan.avg_entry_krw or 0)
    from_avg = f" (평단 대비 {(level / avg - 1) * 100:+.1f}%)" if level and avg else ""
    guard = plan.profit_guard or {}
    if guard_step is not None and guard_step >= 0 and guard_step < len(guard.get("steps") or []):
        step = guard["steps"][guard_step]
        said = (f"수익 보전 {guard_step + 1}단계, 평단 대비 +{_pct(step['trigger_pct'])}에 닿은 뒤 +{_pct(step['floor_pct'])} 선 {_won(level)} 아래로 내려옴, "
                f"보유의 {_pct(step['sell_pct'])} 매도")
    elif guard_step == -1:
        said = (f"수익 보전 추적, 평단 대비 +{_pct(guard.get('trail_activate_pct', 0))}에 닿은 뒤 고점 {_won(float(plan.highest_krw or 0))}에서 "
                f"{_pct(guard.get('trail_pct', 0))} 내려온 선 {_won(level)} 아래로 내려옴")
    elif reason == "stop":
        said = f"손절, 손절선 {_won(level)}{from_avg} 아래로 내려옴" if level else "손절"
    elif reason == "trail":
        said = f"추적 청산, 고점 {_won(float(plan.highest_krw or 0))} 뒤 보호선 {_won(level)}{from_avg} 아래로 내려옴" if level else "추적 청산"
    elif reason in ("time", "time_1520"):
        said = f"시간 청산, {plan.exit_time} 보유 마감" if plan.hold_days == 0 else f"시간 청산, 보유 {plan.hold_days}거래일 마감"
    elif reason == "auction_open":
        said = "시간 청산, 다음 날 시가 동시호가에서 매도"
    elif reason == "close_stop":
        loss = (plan.close_stop or {}).get("loss_pct")
        said = f"마감 손절, 전날 종가가 평단 {_won(avg)} 대비 -{loss}% 선 아래" if loss else "마감 손절"
    elif reason == "manual":
        said = "직접 청산 요청"
    else:
        said = reason
    return f"{said} ({strategy_label(db, plan)})"


# Orders decided before reasons were kept in words have only the short code of their exit.
SHORT = {"stop": "손절", "trail": "추적 청산", "time": "시간 청산", "time_1520": "시간 청산", "close_stop": "마감 손절", "manual": "직접 청산 요청"}


def of_intent(intent: OrderIntent) -> str:
    """The reason kept on the intent, or for an older one the name of its exit."""
    if intent.why:
        return intent.why
    if intent.purpose == "entry":
        return "매수 신호"
    return SHORT.get(intent.reason or "", "청산 매도")
