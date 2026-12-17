"""Sends the orders of trade plans and keeps the plans in step with what the broker filled.

Three rules hold everywhere in this module.

1. An intent is stored before anything is sent, and marked `sending` in its own commit before the call. A crash at any
   point leaves a row that says how far it got.
2. An intent whose call ended without an answer is never sent again. The broker's order list decides whether it exists.
3. A plan changes only by fills the broker reported, never by what an order hoped for.
4. A live intent holds a seat. The database refuses a second live order of a plan and a second live buy of a stock in an
   account (uq_order_intents_*), and the checks of one account run one after another (`_lock`).
"""
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import brokers, notify, sync
from ..auth import now
from ..backtest import service as bt_service
from ..brokers import BrokerError, latency
from ..brokers.base import KST
from ..models import Account, AccountStop, AccountTradingSetting, DaytradeConfig, Fill, Order, OrderIntent, Stock, Strategy, StrategyAssignment, StrategyVersion, TradePlan, TradePlanEvent, TradingControl
from ..security import decrypt_json
from . import close_stop, reasons, sizing

OPEN_STATES = ("waiting", "entering", "holding", "exiting")
# An intent still `sending` after this long was cut off mid-call. It is treated as unknown.
SENDING_TIMEOUT = timedelta(seconds=30)
# A sell in doubt that the broker's list does not show after this long, in this many readings, was never taken. It may
# be sent again: a stop must not wait for ever, and `gate` sells no more than the broker says is left. A buy in doubt is
# never sent again. It keeps its seat until the day is over.
UNKNOWN_TIMEOUT = timedelta(seconds=90)
ABSENT_READINGS = 2
# A buy of a strategy that could not be sent this long after its signal is dropped: its price belongs to that minute.
ENTRY_LIFE = timedelta(seconds=120)
# Not sent yet, so it can be withdrawn without asking the broker.
UNSENT = ("created", "held")
LIVE = (*UNSENT, "sending", "unknown", "accepted")
# The first number of the advisory locks, so that they do not meet locks of other uses.
LOCK_SPACE = 7001
# This many refused orders in a row stop the account.
FAILURE_LIMIT = 3
log = logging.getLogger(__name__)


def control(db: Session) -> TradingControl:
    """The one row of the switch. A database without it gets one that is halted."""
    row = db.get(TradingControl, 1, populate_existing=True)
    if not row:
        row = TradingControl(control_id=1, halted=True, reason="initial state")
        db.add(row)
        db.flush()
    return row


def event(db: Session, plan: TradePlan, kind: str, **detail) -> None:
    # Amounts arrive as Decimal, which JSON does not carry. They are stored as text, exactly.
    db.add(TradePlanEvent(plan_id=plan.plan_id, kind=kind, detail={k: str(v) if isinstance(v, Decimal) else v for k, v in detail.items()} or None))


def tell(db: Session, account: Account, kind: str, plan: TradePlan | None, text: str, dedupe: str | None = None) -> None:
    """Stores a message to the owner of the account. It is sent after the commit that makes it true.

    A message that can not be stored is logged and dropped: the order it speaks of goes on without it.
    """
    try:
        subject = f"[{account.account_alias}] " + (f"{plan.name or plan.symbol} " if plan else "")
        with db.begin_nested():
            notify.emit(db, account.user_id, kind, subject + text, account_id=account.account_id, dedupe=dedupe)
    except Exception:  # noqa: BLE001  a notification must never fail the order path
        log.exception("notification %s was not stored", kind)


def _tell_sent(db: Session, intent: OrderIntent, plan: TradePlan, account: Account) -> None:
    """The request left for the broker. Told once per intent, whatever the answer was and whoever found it."""
    at = (intent.sent_at or now()).astimezone(KST).strftime("%H:%M:%S")
    why = f"\n이유: {intent.why}" if intent.why else ""
    tell(db, account, "order_sent", plan, f"{_side(intent)} 주문 전송: {intent.qty}주, 지정가 {int(intent.limit_price_krw):,}원, 전송 {at}{why}", dedupe=f"order_sent:{intent.intent_id}")


def fill_message(intent: OrderIntent, order: Order, plan: TradePlan, qty: int, amount: Decimal) -> str:
    """What a fill did, why the order was made and, for a sale, what it earned against the plan's average price.

    Called after the fill is counted into the plan. Fees and taxes are not known yet: the broker reports them later."""
    price = amount / qty
    left = max(order.order_qty - order.filled_qty, 0)
    head = f"{'매수' if intent.purpose == 'entry' else '매도'} {'전량' if left == 0 else '부분'} 체결: {qty}주, {int(round(price)):,}원, 금액 {int(round(amount)):,}원"
    if left:
        head += f" (주문 {order.order_qty}주 가운데 {order.filled_qty}주 체결)"
    lines = [head]
    if intent.why:
        lines.append(f"이유: {intent.why}")
    avg = plan.avg_entry_krw or Decimal(0)
    if intent.purpose == "entry":
        stop = f", 손절선 {int(avg * (100 - plan.stop_pct) / 100):,}원" if plan.stop_pct and plan.stop_pct > 0 and avg else ""
        lines.append(f"보유: {plan.held_qty}주, 평단 {int(round(avg)):,}원{stop}")
        return "\n".join(lines)
    if avg:
        gain = (price - avg) * qty
        lines.append(f"이번 매도 손익: {int(round(gain)):+,}원 ({(price / avg - 1) * 100:+.2f}%), 평단 {int(round(avg)):,}원 기준, 수수료와 세금 차감 전")
    if plan.held_qty == 0 and plan.bought_krw:
        total = plan.sold_krw - plan.bought_krw
        lines.append(f"계획 전체 손익: {int(round(total)):+,}원 ({total / plan.bought_krw * 100:+.2f}%), 모두 팔아 계획 종료")
    else:
        lines.append(f"남은 보유: {plan.held_qty}주")
    return "\n".join(lines)


def stop_account(db: Session, account: Account, stop_type: str, reason: str, said: str) -> None:
    db.add(AccountStop(account_id=account.account_id, stop_type=stop_type, reason=reason))
    tell(db, account, "account_stopped", None, f"자동 중지: {said}. 새 진입이 멈췄습니다. 청산은 계속됩니다. 전략 배정 화면에서 사유를 확인하고 풀 수 있습니다.")


def open_stop(db: Session, account_id: int) -> AccountStop | None:
    return db.scalar(select(AccountStop).where(AccountStop.account_id == account_id, AccountStop.resolved_at.is_(None)).limit(1))


def close(db: Session, plan: TradePlan, reason: str) -> None:
    """Ends a plan. Orders of it that were not sent yet are withdrawn, so none can leave after the plan is gone."""
    for intent in db.scalars(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.status.in_(UNSENT))):
        intent.status, intent.hold_reason = "cancelled", intent.hold_reason or "plan_closed"
    plan.state, plan.close_reason, plan.closed_at = "closed", reason, now()
    event(db, plan, "closed", reason=reason)


def today() -> date:
    return now().astimezone(KST).date()


def day_pnl(db: Session, account_id: int) -> Decimal:
    """Profit of an account today: today's plans, and the plans of earlier days that were sold out today.

    A plan counts what it sold, minus what it paid, plus what it still holds at its cost. Shares still held count at
    the price paid, so an open loss shows only once it is sold. A swing plan bought on an earlier day counts on the day
    it closes, with all of its profit or loss: the loss limit of the day sees a swing position when it is sold.
    """
    start = datetime.combine(today(), datetime.min.time(), tzinfo=KST)
    total = Decimal(0)
    for plan in db.scalars(select(TradePlan).where(TradePlan.account_id == account_id, or_(TradePlan.trade_date == today(), TradePlan.closed_at >= start))):
        total += plan.sold_krw - plan.bought_krw + (plan.avg_entry_krw or 0) * plan.held_qty
    return total


def _strategy(db: Session, version_id: int):
    return db.execute(select(Strategy.key, Strategy.archived_at, StrategyVersion.status)
                      .join(StrategyVersion, StrategyVersion.strategy_id == Strategy.strategy_id)
                      .where(StrategyVersion.version_id == version_id)).first()


def _limit_check(db: Session, plan: TradePlan, amount: Decimal, *, where, max_positions: int, budget_krw: Decimal) -> tuple[str, str] | None:
    """Checks max_positions and budget_krw against other working plans matching `where`."""
    # A plan whose buy is on its way or in doubt is working too: its seat is taken.
    taken = select(OrderIntent.plan_id).where(OrderIntent.purpose == "entry", OrderIntent.status.in_(("sending", "unknown")))
    others = db.scalars(select(TradePlan).where(*where, TradePlan.plan_id != plan.plan_id,
                                                or_(TradePlan.state.in_(("entering", "holding", "exiting")), TradePlan.plan_id.in_(taken)))).all()
    if len(others) >= max_positions:
        return "hold", "max_positions"
    # Money already working: what the open plans hold at cost, and what their entry orders may still buy.
    pending = db.scalar(select(func.coalesce(func.sum(OrderIntent.limit_price_krw * (OrderIntent.qty - OrderIntent.applied_qty)), 0)).where(
        OrderIntent.plan_id.in_([p.plan_id for p in others] or [0]), OrderIntent.purpose == "entry", OrderIntent.status.in_(("sending", "unknown", "accepted"))))
    used = sum(((p.avg_entry_krw or 0) * p.held_qty for p in others), Decimal(0)) + pending
    if used + amount > budget_krw:
        return "hold", "over_budget"
    return None


def gate(db: Session, intent: OrderIntent, plan: TradePlan, account: Account) -> tuple[str, str] | None:
    """The checks right before an order leaves. Returns None to send, or (action, reason).

    action `hold` keeps the intent for a later try. action `drop` withdraws the intent and leaves the plan. action `close`
    ends the plan: the reason will not go away.
    """
    entry = intent.purpose == "entry"
    daytrade_cfg = None
    if entry:
        if plan.state != "waiting":
            return "drop", "plan_closed"
        if plan.trade_date != today():
            return "close", "entry_expired"
        if plan.version_id and intent.created_at < now() - ENTRY_LIFE:
            return "drop", "entry_expired"
        version_id = plan.version_id
        if plan.assignment_id:
            assignment = db.get(StrategyAssignment, plan.assignment_id, populate_existing=True, with_for_update=True)
            if (not assignment or not assignment.enabled or assignment.account_id != account.account_id
                    or (version_id is not None and assignment.version_id != version_id)):
                return "drop", "assignment_off"
            version_id = assignment.version_id
        strategy = _strategy(db, version_id) if version_id else None
        module = bt_service.STRATEGIES.get(strategy.key) if strategy else None
        if plan.version_id and plan.assignment_id and (not strategy or not bt_service.STRATEGIES.has(strategy.key)):
            return "drop", "version_not_passed"
        if getattr(module, "EXECUTION_MODE", "") == "ws_daytrade":
            if strategy.status != "passed" or strategy.archived_at is not None:
                return "drop", "version_not_passed"
            cfg = db.scalar(select(DaytradeConfig).where(DaytradeConfig.user_id == account.user_id).with_for_update()
                            .execution_options(populate_existing=True))
            # A stop followed by a restart must not revive an intent from the previous configuration.
            if not cfg or not cfg.enabled or cfg.mode != "live" or cfg.updated_at > plan.created_at:
                return "drop", "assignment_off"
            if db.scalar(select(OrderIntent.intent_id).where(OrderIntent.plan_id == plan.plan_id,
                         OrderIntent.purpose == "exit", OrderIntent.status.in_(LIVE)).limit(1)):
                return "close", "entry_withdrawn"
            if not plan.assignment_id:
                if cfg.account_id != account.account_id or cfg.version_id != plan.version_id:
                    return "drop", "assignment_off"
                daytrade_cfg = cfg
    if intent.reason == close_stop.REASON:
        verdict = close_stop.send_check(db, plan, intent, now())
        if verdict:
            return verdict
    if control(db).halted:
        return "hold", "halted"
    if not entry and intent.reason != "manual" and not account.auto_sell_enabled:
        return "hold", "auto_sell_off"
    setting = db.get(AccountTradingSetting, account.account_id, populate_existing=True)
    if entry and not (setting and setting.auto_enabled):
        return "hold", "account_off"
    if entry and open_stop(db, account.account_id):
        return "hold", "account_stopped"
    if account.connection_status != "connected" or not account.credential:
        return "hold", "account_disconnected"
    blocked = brokers.orders_blocked(account.broker)
    if blocked:
        return "hold", blocked
    if db.scalar(select(func.count()).select_from(OrderIntent).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.status.in_(("unknown", "sending")), OrderIntent.intent_id != intent.intent_id)):
        return "hold", "awaiting_reconcile"
    amount = intent.limit_price_krw * intent.qty
    if entry:
        stock = db.get(Stock, intent.symbol)
        if stock and (stock.trading_status != "normal" or stock.is_managed or stock.caution == "정리매매"):
            return "close", "stock_restricted"
        twin = db.scalar(select(func.count()).select_from(TradePlan).where(TradePlan.account_id == account.account_id, TradePlan.symbol == plan.symbol,
                                                                           TradePlan.state.in_(OPEN_STATES), TradePlan.plan_id != plan.plan_id))
        if twin:
            return "close", "duplicate_plan"
        if setting.daily_loss_limit_krw is not None and day_pnl(db, account.account_id) <= -setting.daily_loss_limit_krw:
            stop_account(db, account, "daily_loss", f"day profit reached -{setting.daily_loss_limit_krw}", "하루 손실 한도 도달")
            return "hold", "account_stopped"
        if amount > sizing.max_order(db, setting):
            return "hold", "over_max_order"
        snapshot = sync.latest_snapshot(db, account.account_id)
        if not snapshot or snapshot.buying_power_krw is None or snapshot.buying_power_krw - _reserved(db, account, snapshot.as_of, intent.intent_id) < amount:
            return "hold", "no_buying_power"
        if plan.assignment_id:
            assignment = db.get(StrategyAssignment, plan.assignment_id)
            limit_hit = _limit_check(
                db, plan, amount,
                where=(TradePlan.assignment_id == plan.assignment_id,),
                max_positions=assignment.max_positions,
                budget_krw=sizing.budget(db, assignment),
            )
            if limit_hit:
                return limit_hit
        elif daytrade_cfg:
            limit_hit = _limit_check(
                db, plan, amount,
                where=(
                    TradePlan.account_id == account.account_id,
                    TradePlan.assignment_id.is_(None),
                    TradePlan.version_id == plan.version_id,
                ),
                max_positions=daytrade_cfg.max_positions,
                budget_krw=daytrade_cfg.budget_krw,
            )
            if limit_hit:
                return limit_hit
    else:
        # A plan sells what it bought and no more, and no more than the broker says can be sold.
        selling = db.scalar(select(func.coalesce(func.sum(OrderIntent.qty - OrderIntent.applied_qty), 0)).where(
            OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == "exit", OrderIntent.status.in_(("sending", "unknown", "accepted")), OrderIntent.intent_id != intent.intent_id))
        snapshot = sync.latest_snapshot(db, account.account_id)
        sellable = next((p.sellable_qty for p in snapshot.positions if p.symbol == intent.symbol), 0) if snapshot else 0
        room = int(min(plan.held_qty - int(selling), sellable))
        if room <= 0:
            return "hold", "nothing_sellable"
        if room < intent.qty:
            event(db, plan, "exit_reduced", wanted=intent.qty, sent=room, sellable=sellable)
            intent.qty = room
    return None


def _api(db: Session, account: Account, fresh: bool = False):
    secret = decrypt_json(account.credential.secret_ciphertext)
    api = brokers.client(account.broker, account.environment, account_id=account.account_id)
    if hasattr(api, "use"):
        api.use(secret)
    return api, sync._token(db, account, secret, api, fresh)


def _lock(db: Session, account_id: int) -> None:
    """One check of an account at a time, in any process. Released by the commit that stores the result."""
    db.execute(select(func.pg_advisory_xact_lock(LOCK_SPACE, int(account_id))))


def _reserved(db: Session, account: Account, as_of: datetime, exclude: int | None = None) -> Decimal:
    """Money promised to buys the last balance does not know of yet: in doubt, on their way, or taken after it was read."""
    return db.scalar(select(func.coalesce(func.sum(OrderIntent.limit_price_krw * (OrderIntent.qty - OrderIntent.applied_qty)), 0)).where(
        OrderIntent.account_id == account.account_id, OrderIntent.purpose == "entry", OrderIntent.intent_id != exclude,
        or_(OrderIntent.status.in_(("sending", "unknown")), (OrderIntent.status == "accepted") & (OrderIntent.sent_at >= as_of))))


def send(db: Session, intent_id: int) -> str:
    """Tries to send one intent. Returns its status afterwards. Safe to call again: only `created` and `held` are tried."""
    with latency.timing() as trace:
        trace.mark("dispatch")
        result = _send(db, intent_id, trace)
        trace.mark("finished")
        log.info("order_latency intent=%s broker=%s side=%s status=%s ms=%s",
                 intent_id, trace.broker, trace.side, result, trace.stages)
        return result


class _StoppedBeforePost(Exception):
    """The original request has not been sent and the freshly loaded gate now blocks it."""


def _send(db: Session, intent_id: int, trace: latency.Trace) -> str:
    account_id = db.scalar(select(OrderIntent.account_id).where(OrderIntent.intent_id == intent_id))
    if account_id is not None:
        trace.mark("lock_start")
        _lock(db, account_id)
        trace.mark("locked")
    intent = db.scalar(select(OrderIntent).where(OrderIntent.intent_id == intent_id).with_for_update().execution_options(populate_existing=True))
    if not intent or intent.status not in UNSENT:
        db.commit()
        return intent.status if intent else "missing"
    plan = db.get(TradePlan, intent.plan_id, populate_existing=True)
    account = db.get(Account, intent.account_id, populate_existing=True, with_for_update=True)
    trace.broker, trace.side = account.broker, intent.side

    def stop(verdict):
        intent.sent_at = None
        action, reason = verdict
        if intent.hold_reason != reason:
            event(db, plan, "order_held", purpose=intent.purpose, reason=reason)
        intent.status, intent.hold_reason = ("held", reason) if action == "hold" else ("cancelled", reason)
        if (reason == "close_stop_expired" and plan.close_stop and plan.state == "holding"
                and plan.close_stop.get("order_day") == today().isoformat()):
            plan.close_stop = {**plan.close_stop, "pending": True}
        if action == "close":
            close(db, plan, "refused")
        elif action == "drop" and intent.purpose == "entry" and plan.state == "waiting" and plan.version_id:
            strategy = _strategy(db, plan.version_id)
            if strategy and getattr(bt_service.STRATEGIES.get(strategy.key), "EXECUTION_MODE", "") == "ws_daytrade":
                close(db, plan, "expired")
        db.commit()
        return intent.status

    verdict = gate(db, intent, plan, account)
    if verdict:
        return stop(verdict)
    intent.status, intent.hold_reason, intent.sent_at = "sending", None, now()
    db.commit()
    trace.mark("sending_committed")
    sent_qty = intent.qty

    def recheck():
        # Only called before a request leaves, after pacing, token renewal or a definite refusal.
        # No SQL lock is held across a sleep or a network request.
        _lock(db, account_id)
        db.refresh(intent, with_for_update=True)
        if intent.status != "sending":
            db.commit()
            raise _StoppedBeforePost
        db.refresh(plan)
        db.refresh(account, with_for_update=True)
        verdict = gate(db, intent, plan, account)
        if not verdict and intent.qty != sent_qty:
            # The broker payload already contains the old quantity.
            verdict = "hold", "quantity_changed"
        if verdict:
            stop(verdict)
            raise _StoppedBeforePost
        db.commit()

    try:
        try:
            api, token = _api(db, account)
            api.before_order = recheck
            if db.new or db.dirty:
                recheck()
            receipt = api.place_order(token, intent.symbol, intent.side, intent.qty, int(intent.limit_price_krw))
        except BrokerError as error:
            if error.code != "broker_auth_failed":
                raise
            # The saved token was refused before the order desk saw anything. One new token, then give up.
            api, token = _api(db, account, fresh=True)
            api.before_order = recheck
            recheck()
            receipt = api.place_order(token, intent.symbol, intent.side, intent.qty, int(intent.limit_price_krw))
    except _StoppedBeforePost:
        return intent.status
    except BrokerError as error:
        if error.code in ("order_unknown", "order_rejected"):
            # The request reached the order desk, or may have. A call that never left is not told as sent.
            _tell_sent(db, intent, plan, account)
        if error.code == "order_unknown":
            intent.status = "unknown"
            event(db, plan, "order_unknown", purpose=intent.purpose, detail=str(error)[:200])
            tell(db, account, "order_rejected", plan, f"{_side(intent)} 주문의 접수 여부를 확인하지 못했습니다. 다시 보내지 않고 증권사의 주문 목록과 대조합니다.")
        elif error.code == "order_rejected":
            intent.status, intent.hold_reason = "rejected", str(error)[:200]
            event(db, plan, "order_rejected", purpose=intent.purpose, detail=str(error)[:200])
            tell(db, account, "order_rejected", plan, f"{_side(intent)} 주문 거절: {str(error)[:200]}")
            if intent.purpose == "entry":
                close(db, plan, "refused")
            _count_failures(db, account)
        else:
            # The call never reached the order desk: the intent is free to be tried again.
            intent.status, intent.hold_reason, intent.sent_at = "held", error.code, None
            event(db, plan, "order_held", purpose=intent.purpose, reason=error.code)
            if error.code == "broker_auth_failed":
                account.connection_status = "check_failed"
        db.commit()
        return intent.status
    trace.mark("accepted")
    _accept(db, intent, plan, account, receipt.order_no, receipt.ref, today())
    db.commit()
    return intent.status


def _accept(db: Session, intent: OrderIntent, plan: TradePlan, account: Account, order_no: str, ref: dict | None, day: date) -> None:
    intent.status, intent.broker_order_no, intent.broker_order_date, intent.broker_ref = "accepted", order_no, day, ref
    # The collector may have read this order from the broker a moment ago. Either way one row stands for it, marked automatic.
    order = db.scalar(select(Order).where(Order.account_id == account.account_id, Order.broker_order_date == day, Order.broker_order_no == order_no))
    if not order:
        order = Order(account_id=account.account_id, broker_order_date=day, broker_order_no=order_no, origin="stockpilot", symbol=intent.symbol, name=plan.name, side=intent.side,
                      status="accepted", ordered_at=intent.sent_at or now(), order_price_krw=intent.limit_price_krw, order_qty=intent.qty, source="auto")
        db.add(order)
        db.flush()
    _tell_sent(db, intent, plan, account)
    order.source = "auto"
    for fill in db.scalars(select(Fill).where(Fill.order_id == order.order_id)):
        fill.source = "auto"
    intent.order_id = order.order_id
    if plan.state == "waiting" and intent.purpose == "entry":
        plan.state = "entering"
    elif plan.state == "holding" and intent.purpose == "exit":
        plan.state = "exiting"
    event(db, plan, "order_accepted", purpose=intent.purpose, order_no=order_no, qty=intent.qty, price=str(intent.limit_price_krw))
    tell(db, account, "order_accepted", plan, f"{_side(intent)} 주문 접수: {intent.qty}주, 지정가 {int(intent.limit_price_krw):,}원")


def _side(intent: OrderIntent) -> str:
    return "진입 매수" if intent.purpose == "entry" else "청산 매도"


def _count_failures(db: Session, account: Account) -> None:
    last = db.scalars(select(OrderIntent.status).where(OrderIntent.account_id == account.account_id, OrderIntent.status.in_(("accepted", "rejected")))
                      .order_by(OrderIntent.intent_id.desc()).limit(FAILURE_LIMIT)).all()
    if len(last) == FAILURE_LIMIT and all(status == "rejected" for status in last) and not open_stop(db, account.account_id):
        stop_account(db, account, "order_failures", f"{FAILURE_LIMIT} orders refused in a row", f"주문 거절 {FAILURE_LIMIT}회 연속")


def reconcile(db: Session, account: Account) -> None:
    """Settles the intents nobody knows the fate of, from the broker's order list of the day they were sent."""
    stale = now() - SENDING_TIMEOUT
    doubtful = db.scalars(select(OrderIntent).where(OrderIntent.account_id == account.account_id,
                                                    (OrderIntent.status == "unknown") | ((OrderIntent.status == "sending") & (OrderIntent.sent_at < stale)))
                          .with_for_update().execution_options(populate_existing=True)).all()
    if not doubtful:
        db.commit()
        return
    api, token = _api(db, account)
    lists: dict[date, list] = {}
    for intent in doubtful:
        plan = db.get(TradePlan, intent.plan_id, populate_existing=True)
        day = intent.sent_at.astimezone(KST).date()
        if day not in lists:
            lists[day] = api.orders(token, day)
        taken = set(db.scalars(select(OrderIntent.broker_order_no).where(OrderIntent.account_id == account.account_id, OrderIntent.broker_order_date == day, OrderIntent.broker_order_no.is_not(None))))
        match = next((o for o in lists[day] if o.order_no not in taken and o.symbol == intent.symbol and o.side == intent.side and o.order_qty == intent.qty
                      and int(o.order_price_krw) == int(intent.limit_price_krw) and o.ordered_at >= intent.sent_at - timedelta(seconds=10)), None)
        if match:
            event(db, plan, "order_found", purpose=intent.purpose, order_no=match.order_no)
            _accept(db, intent, plan, account, match.order_no, api.order_ref(match), day)
            db.flush()
            continue
        intent.absent_count += 1
        if day < today():
            # An order is good for its own day. One that never showed is gone now, and its seat is free.
            intent.status, intent.hold_reason = "cancelled", "not_found_at_broker"
            event(db, plan, "order_not_found", purpose=intent.purpose)
            if intent.purpose == "entry" and plan.state == "waiting":
                close(db, plan, "expired")
        elif intent.purpose == "exit" and intent.reason != close_stop.REASON and intent.sent_at < now() - UNKNOWN_TIMEOUT and intent.absent_count >= ABSENT_READINGS:
            intent.status, intent.hold_reason, intent.sent_at, intent.absent_count = "held", "not_found_at_broker", None, 0
            event(db, plan, "order_not_found", purpose=intent.purpose)
    db.commit()


def apply_fills(db: Session, account: Account, *, plans: set[int] | None = None) -> None:
    """Brings the plans of an account in step with the orders table, which the balance sync keeps current."""
    # Two processes read the same fills. The rows are locked and read afresh, so one fill is counted once.
    active = select(OrderIntent).where(OrderIntent.account_id == account.account_id, OrderIntent.status == "accepted")
    if plans is not None:
        active = active.where(OrderIntent.plan_id.in_(plans))
    for intent in db.scalars(active.order_by(OrderIntent.intent_id).with_for_update().execution_options(populate_existing=True)).all():
        order = db.get(Order, intent.order_id, populate_existing=True) if intent.order_id else None
        if not order:
            continue
        plan = db.get(TradePlan, intent.plan_id, with_for_update=True, populate_existing=True)
        delta = order.filled_qty - intent.applied_qty
        if delta > 0:
            amount = (order.avg_fill_price_krw or 0) * order.filled_qty - intent.applied_krw
            intent.applied_qty, intent.applied_krw = order.filled_qty, intent.applied_krw + amount
            if intent.purpose == "entry":
                plan.bought_krw += amount
                plan.held_qty += delta
                plan.avg_entry_krw = plan.bought_krw / (plan.held_qty + _sold_qty(db, plan))
                plan.highest_krw = max(plan.highest_krw or 0, amount / delta)
                if plan.state == "closed":
                    # Shares came after the plan was closed. They are watched again: nothing may be held without a stop.
                    plan.close_reason, plan.closed_at, plan.state = None, None, "holding"
                    event(db, plan, "reopened", held=plan.held_qty)
                elif plan.state in ("waiting", "entering"):
                    plan.state = "holding"
            else:
                plan.sold_krw += amount
                plan.held_qty -= delta
            log.info("fill_observed intent=%s broker=%s side=%s at=%s", intent.intent_id, account.broker,
                     intent.side, datetime.now(KST).isoformat())
            event(db, plan, "filled", purpose=intent.purpose, qty=delta, price=str(round(amount / delta, 2)), held=plan.held_qty)
            tell(db, account, "filled", plan, fill_message(intent, order, plan, delta, amount))
        finished = order.status in ("filled", "cancelled", "expired") or _left_open(order) == 0
        if finished and order.status != "expired" and order.filled_qty < order.order_qty:
            # The broker no longer holds the rest. This is the confirmation, not the request: `cancel` only asks.
            tell(db, account, "order_cancelled", plan, f"{_side(intent)} 주문 취소 확정: 취소 {order.order_qty - order.filled_qty}주, 체결 {order.filled_qty}주, 주문번호 {intent.broker_order_no}",
                 dedupe=f"order_cancelled:{intent.intent_id}")
        if intent.purpose == "entry" and plan.state == "holding" and not finished and order.status == "partially_filled" and not intent.cancel_requested_at:
            # Part of the entry filled. The plan holds that much and the rest is withdrawn.
            cancel(db, intent)
        if finished:
            if (intent.reason == close_stop.REASON and plan.close_stop and order.status != "expired"
                    and intent.cancel_requested_at and order.filled_qty < order.order_qty
                    and plan.close_stop.get("order_day") == today().isoformat()):
                # A confirmed cancellation releases the unfilled part. Size it again from actual fills.
                plan.close_stop = {**plan.close_stop, "pending": True, "retry_left": intent.qty - intent.applied_qty}
            intent.status = "done"
            if intent.purpose == "entry" and plan.state == "entering" and plan.held_qty == 0:
                close(db, plan, "unfilled")
            elif intent.purpose == "exit" and plan.state == "exiting":
                if plan.held_qty == 0:
                    close(db, plan, intent.reason or "manual")
                else:
                    # The exit ended with shares left. The plan holds again and the next check sells the rest.
                    plan.state = "holding"
    db.commit()


def follow_own_holdings(db: Session, account: Account) -> None:
    """A guard or closing stop laid over shares the investor bought by hand keeps the broker's count and average price.

    Such a plan bought nothing itself, so later buys and sells in the broker's app reach it only through the balance.
    Shares other open plans hold are theirs. A plan selling right now is left alone: the balance may not show that sale yet."""
    _lock(db, account.account_id)
    snapshot = sync.latest_snapshot(db, account.account_id)
    if not snapshot:
        db.commit()
        return
    held = {p.symbol: p for p in snapshot.positions}
    plans = db.scalars(select(TradePlan).where(TradePlan.account_id == account.account_id, TradePlan.state.in_(OPEN_STATES))
                       .with_for_update().execution_options(populate_existing=True)).all()
    for plan in plans:
        if plan.version_id is not None or plan.state != "holding" or not (plan.profit_guard or plan.close_stop):
            continue
        intents = db.scalars(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id)).all()
        if any(i.purpose == "entry" for i in intents) or any(i.status in LIVE or i.created_at >= snapshot.as_of for i in intents):
            continue
        pos = held.get(plan.symbol)
        others = sum(p.held_qty for p in plans if p is not plan and p.symbol == plan.symbol)
        qty = max((pos.position_qty if pos else 0) - others, 0)
        if qty == plan.held_qty and (not pos or plan.avg_entry_krw == pos.avg_price_krw):
            continue
        before = plan.held_qty
        plan.held_qty = qty
        if qty == 0:
            close(db, plan, "manual")
            continue
        if pos.avg_price_krw > 0:
            plan.avg_entry_krw = pos.avg_price_krw
            plan.bought_krw = plan.budget_krw = pos.avg_price_krw * (qty + _sold_qty(db, plan))
            plan.highest_krw = max(plan.highest_krw or 0, pos.avg_price_krw)
        event(db, plan, "own_shares_followed", held_before=before, held=qty, avg_entry_krw=str(plan.avg_entry_krw))
    db.commit()


def _left_open(order: Order) -> int:
    """Shares of an order still waiting at the broker. A partly filled order whose rest was cancelled has none."""
    raw = order.broker_raw or {}
    for key in ("rmn_qty", "ord_remnq"):  # KIS, Kiwoom
        if str(raw.get(key, "")).strip():
            return int(Decimal(str(raw[key]).strip()))
    return order.order_qty - order.filled_qty


def _sold_qty(db: Session, plan: TradePlan) -> int:
    return db.scalar(select(func.coalesce(func.sum(OrderIntent.applied_qty), 0)).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == "exit"))


def cancel(db: Session, intent: OrderIntent) -> bool:
    """Asks the broker to withdraw what is left of an accepted order. Fills that arrive anyway are still applied."""
    plan = db.get(TradePlan, intent.plan_id)
    account = db.get(Account, intent.account_id)
    try:
        api, token = _api(db, account)
        api.cancel_order(token, intent.broker_order_no, intent.broker_ref or {})
    except BrokerError as error:
        event(db, plan, "cancel_failed", purpose=intent.purpose, detail=f"{error.code} {error}"[:200])
        return False
    intent.cancel_requested_at = now()
    event(db, plan, "cancel_requested", purpose=intent.purpose, order_no=intent.broker_order_no)
    return True


def new_intent(db: Session, plan: TradePlan, purpose: str, qty: int, limit_price: int, reason: str | None = None, expected_price: float | None = None,
               why: str | None = None, *, created_at: datetime | None = None) -> OrderIntent | None:
    """Books the seat of a plan's next order. None when the seat is taken: another live order stands for it.

    The database decides, so two processes that ask at the same moment get one seat between them.
    `expected_price` is the price the decision saw. The fills are later measured against it.
    `why` is the reason in words (see reasons.py). Without one the plan's strategy and the exit reason name it.
    """
    if why is None:
        why = reasons.for_exit(db, plan, reason or "manual") if purpose == "exit" else (f"매수 신호 ({reasons.strategy_label(db, plan)})" if plan.version_id else "직접 요청한 매수")
    sequence = db.scalar(select(func.coalesce(func.max(OrderIntent.sequence), 0)).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == purpose)) + 1
    intent = OrderIntent(plan_id=plan.plan_id, account_id=plan.account_id, purpose=purpose, sequence=sequence, side="buy" if purpose == "entry" else "sell",
                         symbol=plan.symbol, qty=qty, limit_price_krw=limit_price, reason=reason, expected_price_krw=expected_price, why=why)
    if created_at is not None:
        intent.created_at = created_at
    try:
        with db.begin_nested():
            db.add(intent)
            db.flush()
    except IntegrityError:
        own = db.scalar(select(OrderIntent.intent_id).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == purpose, OrderIntent.status.in_(LIVE)).limit(1))
        if not own and purpose == "entry":
            # Another plan of the account is buying this stock.
            event(db, plan, "order_held", purpose=purpose, reason="duplicate_plan")
            close(db, plan, "refused")
        return None
    return intent


def settle(db: Session, account: Account, sending: bool = True) -> None:
    """One round for an account with open plans: read the broker, settle doubtful orders, apply fills, try orders not sent yet.

    A step that fails is logged and the next one goes on: the fills already stored and the stops must not wait for it.
    Without `sending` nothing leaves: the market is closed.
    """
    account_id = account.account_id
    for step in (sync.sync_account, reconcile, apply_fills):
        try:
            step(db, account)
        except BrokerError:
            db.rollback()
        except Exception:  # noqa: BLE001  one broken answer must not stop the account's other steps
            db.rollback()
            log.exception("%s failed for account %s", step.__name__, account_id)
    if not sending:
        return
    # Sells first: a stop does not wait behind a buy.
    waiting = db.scalars(select(OrderIntent.intent_id).where(OrderIntent.account_id == account_id, OrderIntent.status.in_(UNSENT))
                         .order_by(OrderIntent.purpose.desc(), OrderIntent.intent_id)).all()
    for intent_id in waiting:
        try:
            send(db, intent_id)
        except Exception:  # noqa: BLE001  one order must not stop the others
            db.rollback()
            log.exception("intent %s was not sent", intent_id)


def as_time(text: str, day: date) -> datetime:
    return datetime.strptime(f"{day.isoformat()} {text}", "%Y-%m-%d %H:%M").replace(tzinfo=KST)
