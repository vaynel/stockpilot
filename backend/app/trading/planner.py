"""Makes the trade plans of the day from the assignments.

An assignment says: this strategy version may trade these stocks in this account, with this budget. The stocks are
those of a watch group, or every stock that has minute bars (a wide assignment). A watch group gets one waiting plan
per stock each trading day. A wide assignment gets a plan only for a stock that came close to its line (screen.py).
The watcher then waits for the entry signal of each plan.

The planner is called every round and makes only what is missing, so a stock added to the group at noon gets its plan
a minute later, and a restart makes nothing twice.
"""
import logging
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth import now
from ..backtest import service
from ..brokers import BrokerError
from ..brokers.base import KST
from ..market import bars, disclosures, feed, instruments, investors
from ..market.bars import slot_of
from ..models import Account, AccountTradingSetting, MarketDay, OrderIntent, Stock, Strategy, StrategyAssignment, StrategyVersion, TradePlan, TradePlanSkip, UserSetting, WatchGroup
from ..strategy import common as sb
from . import executor, screen, sizing

log = logging.getLogger(__name__)

# An assignment of a watch group watches this many stocks at most: every waiting plan costs a quote call a minute.
GROUP_LIMIT = 30


def market_open(db: Session, day: date) -> bool:
    """Whether the market opens on `day`. The broker's calendar is read once a day. Without it, a weekday counts as open."""
    known = db.get(MarketDay, day)
    if known:
        return known.is_open
    quotes = feed.quote_api(db, "trading_days")
    if quotes:
        try:
            listed = quotes[0].trading_days(quotes[1], day)
        except BrokerError:
            listed = {}
        for each, is_open in listed.items():
            db.execute(insert(MarketDay).values(day=each, is_open=is_open).on_conflict_do_update(index_elements=["day"], set_={"is_open": is_open, "checked_at": now()}))
        db.commit()
        if day in listed:
            return listed[day]
    return day.weekday() < 5


def restricted(stock: Stock | None) -> bool:
    return bool(stock and (stock.trading_status != "normal" or stock.is_managed or stock.caution == "정리매매"))


_risk_check_failed: list[str] = []


def risk_disclosed(db: Session, account_id: int, symbol: str, today: date) -> bool:
    """Whether the stock has a risk disclosure in the last 30 days, for an investor who chose to keep such stocks out.

    The switch is off unless the investor turned it on, and then nothing is looked up. Only stored disclosures are
    read: a stock whose filings were never collected passes.
    """
    try:
        # In a savepoint: this check is an extra, and a failure here, such as a database that has not been migrated yet, must leave the plans as they were.
        with db.begin_nested():
            chosen = db.scalar(select(UserSetting.exclude_risk_disclosures).join(Account, Account.user_id == UserSetting.user_id).where(Account.account_id == account_id))
            return bool(chosen) and bool(disclosures.between(db, [symbol], today - timedelta(days=disclosures.RISK_DAYS), today, risk_only=True, limit=1))
    except Exception:  # noqa: BLE001
        if not _risk_check_failed:  # once a process: the planner asks for every candidate every minute
            log.exception("risk disclosures could not be read: no stock is kept out for them")
            _risk_check_failed.append(symbol)
        return False


def last_session(db: Session, today: date) -> date:
    """The newest trading day before `today`. A day the calendar does not know counts when it is a weekday."""
    day = today - timedelta(days=1)
    for _ in range(30):
        known = db.get(MarketDay, day)
        if known.is_open if known else day.weekday() < 5:
            break
        day -= timedelta(days=1)
    return day


def ordering(db: Session, assignment: StrategyAssignment, version: StrategyVersion, key: str, halted: bool) -> tuple[str, str]:
    """Eligibility for new plans, before the trading calendar, entry window and market signals."""
    if halted:
        return "halted", "모든 계좌의 자동 주문이 정지됐습니다."
    if not assignment.enabled:
        return "account_off", "이 전략 배정이 꺼져 있습니다."
    setting = db.get(AccountTradingSetting, assignment.account_id)
    if not (setting and setting.auto_enabled):
        return "account_off", "이 계좌의 자동매수가 꺼져 있습니다."
    if version.status != "passed":
        return "version_not_passed", "이 전략 버전은 정식 검증을 통과하지 못했습니다."
    if executor.open_stop(db, assignment.account_id):
        return "account_stopped", "이 계좌의 자동 중지를 해제해야 새 계획을 만들 수 있습니다."
    if not service.STRATEGIES.has(key):
        return "no_rules", "서버에 이 전략의 매매 규칙이 없습니다."
    return "on", "진입 조건을 충족하면 자동매수할 수 있습니다."


def working(db: Session, moment: datetime, history, universe: str):
    """The assignments of one kind that may make plans now, each with its version, strategy module and numbers.

    Nothing on a closed day, after a strategy's last entry time, for an account that is switched off, or while
    everything is halted: a plan made then would only wait and expire.
    """
    local = moment.astimezone(KST)
    halted = executor.control(db).halted
    if halted or not market_open(db, local.date()):
        return
    minute = slot_of(local.strftime("%H%M"))
    for assignment in db.scalars(select(StrategyAssignment).where(StrategyAssignment.enabled, StrategyAssignment.universe == universe).order_by(StrategyAssignment.assignment_id)).all():
        version = db.get(StrategyVersion, assignment.version_id)
        key = db.get(Strategy, version.strategy_id).key
        state, _ = ordering(db, assignment, version, key, halted)
        if state != "on":
            continue
        module = service.STRATEGIES[key]
        params = module.Params(**version.params)
        if minute > slot_of(params.entry_until):
            continue
        # A strategy with `market_ok` makes no plan on a day the market does not allow, as its backtest did.
        if hasattr(module, "market_ok") and module.market_days(params) and not module.market_ok(history(module.MARKET_SYMBOL), params):
            continue
        yield assignment, version, module, params


def planned_and_held(db: Session, assignment: StrategyAssignment, today: date) -> tuple[set[str], set[str]]:
    """Stocks the assignment planned today, and stocks an open plan of the account holds."""
    planned = set(db.scalars(select(TradePlan.symbol).where(TradePlan.assignment_id == assignment.assignment_id, TradePlan.trade_date == today)))
    # A swing plan of an earlier day may still hold the stock. The account gets no second plan for it until that one ends.
    return planned, set(db.scalars(select(TradePlan.symbol).where(TradePlan.account_id == assignment.account_id, TradePlan.state.in_(executor.OPEN_STATES))))


def taken(db: Session, assignment: StrategyAssignment, today: date) -> set[str]:
    """Stocks the assignment may not plan again today: planned already, or held by an open plan of the account."""
    planned, held = planned_and_held(db, assignment, today)
    return planned | held


def note_skips(db: Session, assignment: StrategyAssignment, version: StrategyVersion, today: date, skipped: dict[str, tuple[str, str | None, dict | None]]) -> None:
    """Keeps the record of the candidates that did not become a plan: for each stock the newest (reason, name, detail).

    It only records. It is called after the plans of the round are committed, and a failure here is put aside, so the
    record can never keep a plan from being made. A reason is written when it is new or has changed, and the row of a
    stock that got its plan after all is removed.
    """
    try:
        planned, _ = planned_and_held(db, assignment, today)
        known = dict(db.execute(select(TradePlanSkip.symbol, TradePlanSkip.reason).where(TradePlanSkip.assignment_id == assignment.assignment_id, TradePlanSkip.trade_date == today)).all())
        gone = [symbol for symbol in known if symbol in planned]
        if gone:
            db.execute(delete(TradePlanSkip).where(TradePlanSkip.assignment_id == assignment.assignment_id, TradePlanSkip.trade_date == today, TradePlanSkip.symbol.in_(gone)))
        rows = [{"account_id": assignment.account_id, "assignment_id": assignment.assignment_id, "version_id": version.version_id, "trade_date": today, "symbol": symbol, "name": name, "reason": reason, "detail": detail}
                for symbol, (reason, name, detail) in skipped.items() if symbol not in planned and known.get(symbol) != reason]
        for start in range(0, len(rows), 1000):
            statement = insert(TradePlanSkip).values(rows[start: start + 1000])
            db.execute(statement.on_conflict_do_update(constraint="uq_trade_plan_skips_assignment_symbol_day",
                                                       set_={"reason": statement.excluded.reason, "detail": statement.excluded.detail, "name": statement.excluded.name, "updated_at": func.now()}))
        db.commit()
    except Exception:  # noqa: BLE001  the record is for reading later, and the round of the open plans must go on without it
        db.rollback()
        log.exception("skipped candidates of assignment %s were not recorded", assignment.assignment_id)


# The record of passed-over candidates is kept this many days. A wide assignment writes hundreds of rows a day.
SKIP_KEEP_DAYS = 90


def prune_skips(db: Session, today: date, keep_days: int = SKIP_KEEP_DAYS) -> int:
    """Deletes the passed-over candidates of days older than the keeping time. Returns how many rows went.

    The collector calls it. It touches only that record: plans, orders and candidates of the day stay.
    """
    removed = db.execute(delete(TradePlanSkip).where(TradePlanSkip.trade_date < today - timedelta(days=keep_days))).rowcount
    db.commit()
    return removed or 0


def make(db: Session, assignment: StrategyAssignment, version: StrategyVersion, module, params, symbol: str, name: str, history, today: date) -> str | None:
    """One waiting plan for one stock, unless the stock or its history rules it out.

    Returns nothing when the plan was made, and otherwise the reason it was not (one of models.SKIP_REASONS).
    """
    stock = db.get(Stock, symbol)
    if restricted(stock):
        return "restricted"
    if instruments.is_rate_product(stock.name if stock else name):
        return "rate_product"  # Interest, not a breakout: see app/market/instruments.py.
    if getattr(module, "STOCK_ONLY", False) and instruments.is_etf(stock.name if stock else name):
        return "not_eligible"
    if risk_disclosed(db, assignment.account_id, symbol, today):
        return "risk_disclosure"
    past = history(symbol)
    # A strategy with `eligible` trades a stock only when its earlier days allow it, such as after foreigners bought.
    if hasattr(module, "eligible") and module.flow_days(params) > 0:
        need = module.flow_days(params)
        window = past[-need:]
        known = investors.flows(db, symbol)
        if window and window[-1].day not in known:
            investors.ensure(db, symbol, today, days=max(need * 3, 14))
            known = investors.flows(db, symbol)
        if not module.eligible([known.get(d.day) for d in window], params):
            return "not_eligible"
    if hasattr(module, "eligible_mkrw") and module.flow_mkrw_days(params) > 0:
        need = module.flow_mkrw_days(params)
        known_m = investors.flows_mkrw(db, symbol)
        if not module.eligible_mkrw([known_m.get(d.day) for d in past[-need:]], past, params):
            return "not_eligible"
    if hasattr(module, "ready_to_enter") and not module.ready_to_enter(past, params):
        return "not_eligible"
    if any(bars.breaks(past)[-module.history_days(params):]):
        return "price_break"  # A split or a change of price basis in the days the rules read: its fall or rise is not real.
    atr = sb.atr_pct(past, params.atr_days)
    if atr is None:
        return "no_history"  # Too little history to size a stop.
    plan = TradePlan(account_id=assignment.account_id, assignment_id=assignment.assignment_id, version_id=version.version_id, trade_date=today, symbol=symbol,
                     name=name, budget_krw=sizing.budget(db, assignment), stop_pct=round(sb.stop_pct(atr, params), 3), trail_pct=round(sb.trail_pct(atr, params), 3), exit_time=params.exit_time,
                     hold_days=params.hold_days)
    db.add(plan)
    db.flush()
    executor.event(db, plan, "created", by="assignment", atr_pct=round(atr, 3))
    return None


def plan_day(db: Session, moment: datetime, history) -> dict[str, int]:
    """Makes the missing plans of today for the assignments of a watch group: one for each stock of the group.

    `history(symbol)` gives the daily bars before today, for the stop distances.
    """
    today = moment.astimezone(KST).date()
    count = {"made": 0, "assignments": 0}
    for assignment, version, module, params in working(db, moment, history, "watch_group"):
        if getattr(module, "EXECUTION_MODE", "") in ("ws_daytrade", "auction_overnight"):
            continue  # Managed by stockpilot-daytrader (WebSocket) or auction.py (call auction) instead of 1-minute polling.
        group = db.get(WatchGroup, assignment.watch_group_id) if assignment.watch_group_id else None
        if not group:
            continue
        count["assignments"] += 1
        planned, held = planned_and_held(db, assignment, today)
        skipped: dict[str, tuple[str, str | None, dict | None]] = {}
        def item_order(item):
            if hasattr(module, "rank_score"):
                sc = module.rank_score(history(item.symbol), params)
                return (-(float(sc) if sc is not None else -1e9), item.sort_order, item.symbol)
            return (0.0, item.sort_order, item.symbol)

        for place, item in enumerate(sorted(group.items, key=item_order)):
            if item.symbol in planned:
                continue
            if place >= GROUP_LIMIT:
                skipped[item.symbol] = ("over_limit", item.name, {"limit": GROUP_LIMIT})
            elif item.symbol in held:
                skipped[item.symbol] = ("held", item.name, None)
            else:
                reason = make(db, assignment, version, module, params, item.symbol, item.name, history, today)
                if reason:
                    skipped[item.symbol] = (reason, item.name, None)
                else:
                    count["made"] += 1
        db.commit()
        note_skips(db, assignment, version, today, skipped)
    return count


def plan_wide(db: Session, moment: datetime, history, prices, chosen: dict) -> dict[str, int]:
    """Makes plans for the wide assignments: only for candidates whose price came close to their line.

    The candidates of a day are chosen once from the daily bars (screen.choose). `prices(symbols)` reads the running
    day of many stocks in a few calls. `chosen` is the caller's memory of today's candidates, so that the table is
    read once a day and not once a minute.
    """
    today = moment.astimezone(KST).date()
    count = {"made": 0, "candidates": 0, "not_ready": 0}
    for assignment, version, module, params in working(db, moment, history, "bars_all"):
        if not screen.supports(module):
            continue
        key = (assignment.assignment_id, today)
        if key not in chosen:
            found = screen.lines(db, assignment.assignment_id, today)
            if not found and screen.choose(db, assignment, module, params, today, last_session(db, today)) < 0:
                count["not_ready"] += 1
                continue
            chosen[key] = found or screen.lines(db, assignment.assignment_id, today)
        lines = chosen[key]
        count["candidates"] += len(lines)
        planned, held = planned_and_held(db, assignment, today)
        have = planned | held
        room = screen.PLAN_LIMIT - db.scalar(select(func.count()).select_from(TradePlan).where(TradePlan.assignment_id == assignment.assignment_id, TradePlan.state.in_(executor.OPEN_STATES)))
        todo = [symbol for symbol in lines if symbol not in have]
        names = dict(db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_([s for s in lines if s not in planned] or [""]))).all())
        # A candidate the account already holds is passed over whatever its price does.
        skipped: dict[str, tuple[str, str | None, dict | None]] = {symbol: ("held", names.get(symbol), {"line_krw": lines[symbol]}) for symbol in lines if symbol in held and symbol not in planned}
        if room <= 0 or not todo:
            # No price was read this round, so the other candidates keep the reason they had.
            note_skips(db, assignment, version, today, skipped)
            continue
        quotes = prices(todo)
        reach = {symbol: quotes[symbol]["high"] / lines[symbol] for symbol in todo if symbol in quotes}
        for symbol in todo:
            if symbol not in reach:
                skipped[symbol] = ("no_quote", names.get(symbol), {"line_krw": lines[symbol]})
            elif reach[symbol] < 1 - screen.NEAR_PCT / 100:
                skipped[symbol] = ("not_near", names.get(symbol) or quotes[symbol].get("name"), {"line_krw": lines[symbol], "near_pct": screen.NEAR_PCT})
        # The highest flow_score first for flow-ranked strategies, otherwise closest to the breakout line first.
        near = [s for s in reach if reach[s] >= 1 - screen.NEAR_PCT / 100]
        if hasattr(module, "flow_score") and hasattr(module, "flow_mkrw_days") and module.flow_mkrw_days(params) > 0 and near:
            need_m = module.flow_mkrw_days(params)
            fmap = investors.flows_mkrw_many(db, near, today - timedelta(days=max(need_m * 3, 45)))

            def near_key(sym: str) -> tuple[float, float, str]:
                p_hist = history(sym)
                win = [fmap.get(sym, {}).get(d.day) for d in p_hist[-need_m:]]
                sc = module.flow_score(win, p_hist, params)
                return (-(float(sc) if sc is not None else -1e9), -reach[sym], sym)
        else:
            def near_key(sym: str) -> tuple[float, float, str]:
                return (0.0, -reach[sym], sym)

        for symbol in sorted(near, key=near_key):
            name = names.get(symbol) or quotes[symbol].get("name")
            if room <= 0:
                skipped[symbol] = ("over_limit", name, {"line_krw": lines[symbol], "limit": screen.PLAN_LIMIT})
                continue
            stock = db.get(Stock, symbol)
            reason = make(db, assignment, version, module, params, symbol, stock.name if stock else quotes[symbol]["name"], history, today)
            if reason:
                skipped[symbol] = (reason, name, {"line_krw": lines[symbol]})
            else:
                count["made"] += 1
                room -= 1
        db.commit()
        note_skips(db, assignment, version, today, skipped)
    return count


def sessions_since(db: Session, start: date, end: date) -> int:
    """Trading days after `start` up to and including `end`. A day the calendar does not know counts when it is a weekday."""
    known = dict(db.execute(select(MarketDay.day, MarketDay.is_open).where(MarketDay.day > start, MarketDay.day <= end)).all())
    count, day = 0, start + timedelta(days=1)
    while day <= end:
        count += known.get(day, day.weekday() < 5)
        day += timedelta(days=1)
    return count


def close_stale(db: Session, moment: datetime) -> int:
    """Waiting plans of earlier days never entered. They are closed so that only today's plans are open.

    One whose buy is in doubt stays until the broker's list has said what became of it.
    """
    today = moment.astimezone(KST).date()
    in_doubt = select(OrderIntent.plan_id).where(OrderIntent.status.in_(("sending", "unknown", "accepted")))
    stale = db.scalars(select(TradePlan).where(TradePlan.state == "waiting", TradePlan.trade_date < today, TradePlan.plan_id.not_in(in_doubt))).all()
    for plan in stale:
        executor.close(db, plan, "expired")
    db.commit()
    return len(stale)


def day_before(day: date) -> date:
    return day - timedelta(days=1)
