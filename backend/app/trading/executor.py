"""Sends the orders of trade plans and keeps the plans in step with what the broker filled.

Three rules hold everywhere in this module.

1. An intent is stored before anything is sent, and marked `sending` in its own commit before the call. A crash at any
   point leaves a row that says how far it got.
2. An intent whose call ended without an answer is never sent again. The broker's order list decides whether it exists.
3. A plan changes only by fills the broker reported, never by what an order hoped for.
"""
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import brokers, notify, sync
from ..auth import now
from ..brokers import BrokerError
from ..brokers.base import KST
from ..models import Account, AccountStop, AccountTradingSetting, Fill, Order, OrderIntent, Stock, StrategyAssignment, TradePlan, TradePlanEvent, TradingControl
from ..security import decrypt_json
from . import sizing

OPEN_STATES = ("waiting", "entering", "holding", "exiting")
# An intent still `sending` after this long was cut off mid-call. It is treated as unknown.
SENDING_TIMEOUT = timedelta(seconds=30)
# An unknown intent the broker's list does not show after this long was never taken. It may be sent again.
UNKNOWN_TIMEOUT = timedelta(seconds=90)
# This many refused orders in a row stop the account.
FAILURE_LIMIT = 3
log = logging.getLogger(__name__)


def control(db: Session) -> TradingControl:
    """The one row of the switch. A database without it gets one that is halted."""
    row = db.get(TradingControl, 1)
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
    tell(db, account, "order_sent", plan, f"{_side(intent)} 주문 전송: {intent.qty}주, 지정가 {int(intent.limit_price_krw):,}원, 전송 {at}", dedupe=f"order_sent:{intent.intent_id}")


def stop_account(db: Session, account: Account, stop_type: str, reason: str, said: str) -> None:
    db.add(AccountStop(account_id=account.account_id, stop_type=stop_type, reason=reason))
    tell(db, account, "account_stopped", None, f"자동 중지: {said}. 새 진입이 멈췄습니다. 청산은 계속됩니다. 전략 배정 화면에서 사유를 확인하고 풀 수 있습니다.")


def open_stop(db: Session, account_id: int) -> AccountStop | None:
    return db.scalar(select(AccountStop).where(AccountStop.account_id == account_id, AccountStop.resolved_at.is_(None)).limit(1))


def close(db: Session, plan: TradePlan, reason: str) -> None:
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


def gate(db: Session, intent: OrderIntent, plan: TradePlan, account: Account) -> tuple[str, str] | None:
    """The checks right before an order leaves. Returns None to send, or (action, reason).

    action `hold` keeps the intent for a later try. action `close` ends the plan: the reason will not go away.
    """
    entry = intent.purpose == "entry"
    if control(db).halted:
        return "hold", "halted"
    setting = db.get(AccountTradingSetting, account.account_id)
    if entry and not (setting and setting.auto_enabled):
        return "hold", "account_off"
    if entry and open_stop(db, account.account_id):
        return "hold", "account_stopped"
    if account.connection_status != "connected" or not account.credential:
        return "hold", "account_disconnected"
    if not hasattr(brokers.BROKERS[account.broker], "place_order"):
        return "hold", "broker_orders_unsupported"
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
        if not snapshot or snapshot.buying_power_krw is None or snapshot.buying_power_krw < amount:
            return "hold", "no_buying_power"
        if plan.assignment_id:
            assignment = db.get(StrategyAssignment, plan.assignment_id)
            others = db.scalars(select(TradePlan).where(TradePlan.assignment_id == plan.assignment_id, TradePlan.state.in_(("entering", "holding", "exiting")), TradePlan.plan_id != plan.plan_id)).all()
            if len(others) >= assignment.max_positions:
                return "hold", "max_positions"
            # Money already working: what the open plans hold at cost, and what their entry orders may still buy.
            pending = db.scalar(select(func.coalesce(func.sum(OrderIntent.limit_price_krw * (OrderIntent.qty - OrderIntent.applied_qty)), 0)).where(
                OrderIntent.plan_id.in_([p.plan_id for p in others] or [0]), OrderIntent.purpose == "entry", OrderIntent.status.in_(("sending", "unknown", "accepted"))))
            used = sum(((p.avg_entry_krw or 0) * p.held_qty for p in others), Decimal(0)) + pending
            if used + amount > sizing.budget(db, assignment):
                return "hold", "over_budget"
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
    api = brokers.client(account.broker, account.environment)
    if hasattr(api, "use"):
        api.use(secret)
    return api, sync._token(db, account, secret, api, fresh)


def send(db: Session, intent_id: int) -> str:
    """Tries to send one intent. Returns its status afterwards. Safe to call again: only `created` and `held` are tried."""
    intent = db.scalar(select(OrderIntent).where(OrderIntent.intent_id == intent_id).with_for_update())
    if not intent or intent.status not in ("created", "held"):
        db.commit()
        return intent.status if intent else "missing"
    plan = db.get(TradePlan, intent.plan_id)
    account = db.get(Account, intent.account_id)
    verdict = gate(db, intent, plan, account)
    if verdict:
        action, reason = verdict
        if intent.hold_reason != reason:
            event(db, plan, "order_held", purpose=intent.purpose, reason=reason)
        intent.status, intent.hold_reason = ("cancelled", reason) if action == "close" else ("held", reason)
        if action == "close":
            close(db, plan, "refused")
        db.commit()
        return intent.status
    intent.status, intent.hold_reason, intent.sent_at = "sending", None, now()
    db.commit()
    try:
        try:
            api, token = _api(db, account)
            receipt = api.place_order(token, intent.symbol, intent.side, intent.qty, int(intent.limit_price_krw))
        except BrokerError as error:
            if error.code != "broker_auth_failed":
                raise
            # The saved token was refused before the order desk saw anything. One new token, then give up.
            api, token = _api(db, account, fresh=True)
            receipt = api.place_order(token, intent.symbol, intent.side, intent.qty, int(intent.limit_price_krw))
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
    _accept(db, intent, plan, account, receipt.order_no, receipt.ref)
    db.commit()
    return intent.status


def _accept(db: Session, intent: OrderIntent, plan: TradePlan, account: Account, order_no: str, ref: dict | None) -> None:
    day = today()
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
    """Settles the intents nobody knows the fate of, from the broker's order list of today."""
    stale = now() - SENDING_TIMEOUT
    doubtful = db.scalars(select(OrderIntent).where(OrderIntent.account_id == account.account_id,
                                                    (OrderIntent.status == "unknown") | ((OrderIntent.status == "sending") & (OrderIntent.sent_at < stale)))).all()
    if not doubtful:
        return
    api, token = _api(db, account)
    listed = api.orders(token, today())
    taken = set(db.scalars(select(OrderIntent.broker_order_no).where(OrderIntent.account_id == account.account_id, OrderIntent.broker_order_date == today(), OrderIntent.broker_order_no.is_not(None))))
    for intent in doubtful:
        plan = db.get(TradePlan, intent.plan_id)
        match = next((o for o in listed if o.order_no not in taken and o.symbol == intent.symbol and o.side == intent.side and o.order_qty == intent.qty
                      and int(o.order_price_krw) == int(intent.limit_price_krw) and o.ordered_at >= intent.sent_at - timedelta(seconds=10)), None)
        if match:
            taken.add(match.order_no)
            event(db, plan, "order_found", purpose=intent.purpose, order_no=match.order_no)
            _accept(db, intent, plan, account, match.order_no, {"KRX_FWDG_ORD_ORGNO": str((match.raw or {}).get("ord_gno_brno", "")).strip()})
        elif intent.sent_at < now() - UNKNOWN_TIMEOUT:
            # Long enough for the broker's list to show it. It was never taken, so the intent may go again.
            intent.status, intent.hold_reason, intent.sent_at = "held", "not_found_at_broker", None
            event(db, plan, "order_not_found", purpose=intent.purpose)
    db.commit()


def apply_fills(db: Session, account: Account) -> None:
    """Brings the plans of an account in step with the orders table, which the balance sync keeps current."""
    for intent in db.scalars(select(OrderIntent).where(OrderIntent.account_id == account.account_id, OrderIntent.status == "accepted")):
        order = db.get(Order, intent.order_id) if intent.order_id else None
        if not order:
            continue
        plan = db.get(TradePlan, intent.plan_id)
        delta = order.filled_qty - intent.applied_qty
        if delta > 0:
            amount = (order.avg_fill_price_krw or 0) * order.filled_qty - intent.applied_krw
            intent.applied_qty, intent.applied_krw = order.filled_qty, intent.applied_krw + amount
            if intent.purpose == "entry":
                plan.bought_krw += amount
                plan.held_qty += delta
                plan.avg_entry_krw = plan.bought_krw / (plan.held_qty + _sold_qty(db, plan))
                plan.highest_krw = max(plan.highest_krw or 0, amount / delta)
                if plan.state in ("waiting", "entering"):
                    plan.state = "holding"
            else:
                plan.sold_krw += amount
                plan.held_qty -= delta
            event(db, plan, "filled", purpose=intent.purpose, qty=delta, price=str(round(amount / delta, 2)), held=plan.held_qty)
            done = f", 계획 손익 {int(plan.sold_krw - plan.bought_krw):+,}원" if intent.purpose == "exit" and plan.held_qty == 0 else ""
            left = max(order.order_qty - order.filled_qty, 0)
            tell(db, account, "filled", plan, f"{'매수' if intent.purpose == 'entry' else '매도'} {'전량' if left == 0 else '부분'} 체결: {delta}주, {int(round(amount / delta)):,}원, "
                                              f"누적 {order.filled_qty}주, 잔량 {left}주, 보유 {plan.held_qty}주{done}")
        finished = order.status in ("filled", "cancelled", "expired") or _left_open(order) == 0
        if finished and order.status != "expired" and order.filled_qty < order.order_qty:
            # The broker no longer holds the rest. This is the confirmation, not the request: `cancel` only asks.
            tell(db, account, "order_cancelled", plan, f"{_side(intent)} 주문 취소 확정: 취소 {order.order_qty - order.filled_qty}주, 체결 {order.filled_qty}주, 주문번호 {intent.broker_order_no}",
                 dedupe=f"order_cancelled:{intent.intent_id}")
        if intent.purpose == "entry" and plan.state == "holding" and not finished and order.status == "partially_filled" and not intent.cancel_requested_at:
            # Part of the entry filled. The plan holds that much and the rest is withdrawn.
            cancel(db, intent)
        if finished:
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


def new_intent(db: Session, plan: TradePlan, purpose: str, qty: int, limit_price: int, reason: str | None = None, expected_price: float | None = None) -> OrderIntent:
    """Stores the next order of a plan. The sequence makes a second writer of the same step fail instead of doubling it.

    `expected_price` is the price the decision saw. The fills are later measured against it.
    """
    sequence = db.scalar(select(func.coalesce(func.max(OrderIntent.sequence), 0)).where(OrderIntent.plan_id == plan.plan_id, OrderIntent.purpose == purpose)) + 1
    intent = OrderIntent(plan_id=plan.plan_id, account_id=plan.account_id, purpose=purpose, sequence=sequence, side="buy" if purpose == "entry" else "sell",
                         symbol=plan.symbol, qty=qty, limit_price_krw=limit_price, reason=reason, expected_price_krw=expected_price)
    db.add(intent)
    db.flush()
    return intent


def settle(db: Session, account: Account) -> None:
    """One round for an account with open plans: read the broker, settle doubtful orders, apply fills, try held orders."""
    try:
        sync.sync_account(db, account)
    except BrokerError:
        db.rollback()
    try:
        reconcile(db, account)
    except BrokerError:
        db.rollback()
    apply_fills(db, account)
    for intent_id in db.scalars(select(OrderIntent.intent_id).where(OrderIntent.account_id == account.account_id, OrderIntent.status == "held")).all():
        send(db, intent_id)


def as_time(text: str, day: date) -> datetime:
    return datetime.strptime(f"{day.isoformat()} {text}", "%Y-%m-%d %H:%M").replace(tzinfo=KST)
