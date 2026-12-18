"""Next-session exits based only on a settled account close after explicit activation."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from math import isfinite

from sqlalchemy import func, select

from .. import brokers, sync
from ..brokers.base import KST
from .ticks import floor_price
from ..models import Account, AccountDaily, Fill, MarketDay, Order, OrderIntent, PositionDaily

REASON = "close_stop"
FRESH = timedelta(minutes=3)


def previous_session(db, today):
    day = today - timedelta(days=1)
    while True:
        calendar = db.get(MarketDay, day)
        is_open = calendar.is_open if calendar else day.weekday() < 5
        if is_open:
            return day
        day -= timedelta(days=1)


def available_quantity(db, plan, moment):
    """Deduct sales since the close even if later purchases restored the original balance."""
    rule = plan.close_stop
    snapshot = sync.latest_snapshot(db, plan.account_id)
    if not snapshot or abs(moment - snapshot.as_of) > FRESH:
        return None
    pos = next((p for p in snapshot.positions if p.symbol == plan.symbol), None)
    if not pos:
        return 0
    first = datetime.fromisoformat(rule["snapshot_at"])
    fills = db.scalars(select(Fill).where(Fill.account_id == plan.account_id, Fill.symbol == plan.symbol,
        Fill.side == "sell", Fill.executed_at > first, Fill.executed_at <= moment)).all()
    singles = {f.order_id for f in fills if f.granularity == "single" and f.order_id is not None}
    sold = sum(f.qty for f in fills if f.granularity != "order_total" or f.order_id not in singles)
    applied = db.scalar(select(func.coalesce(func.sum(OrderIntent.applied_qty), 0)).where(
        OrderIntent.plan_id == plan.plan_id, OrderIntent.reason == REASON, OrderIntent.created_at > first))
    sold = max(sold, int(applied), rule["base_qty"] - pos.position_qty)
    target_left = rule["target_qty"] - sold
    if target_left <= 0:
        return 0
    # A separate sell already reserved at the broker can also satisfy this signal.
    from . import executor
    market_day = moment.astimezone(KST).date()
    orders = db.scalars(select(Order).where(Order.account_id == plan.account_id, Order.symbol == plan.symbol,
        Order.side == "sell", Order.broker_order_date == market_day, Order.status.in_(("accepted", "partially_filled"))))
    reserved = sum(max(0, executor._left_open(order)) for order in orders)
    room = min(target_left - reserved, pos.sellable_qty, rule.get("retry_left", target_left))
    if plan.profit_guard or plan.version_id:
        room = min(room, plan.held_qty)
    return room if room > 0 else None


def send_check(db, plan, intent, moment):
    from . import executor
    rule = plan.close_stop
    local = moment.astimezone(KST)
    if (not rule or plan.state != "holding" or rule.get("order_day") != local.date().isoformat()
            or not time(9) <= local.time() < time(15, 30) or moment - intent.created_at > FRESH):
        return "drop", "close_stop_expired"
    room = available_quantity(db, plan, moment)
    if room is None:
        return "hold", "close_stop_stale_balance"
    if not room:
        return "drop", "nothing_sellable"
    if room < intent.qty:
        executor.event(db, plan, "exit_reduced", wanted=intent.qty, sent=room)
        intent.qty = room
    return None


def recovered_during_gap(db, plan, start, prior, loss_pct):
    """A restart can miss the recovering close between two separate drawdowns."""
    rows = db.execute(select(PositionDaily.trade_date, AccountDaily.as_of, MarketDay.is_open)
        .join(AccountDaily, (AccountDaily.account_id == PositionDaily.account_id)
              & (AccountDaily.trade_date == PositionDaily.trade_date))
        .outerjoin(MarketDay, MarketDay.day == PositionDaily.trade_date)
        .where(PositionDaily.account_id == plan.account_id, PositionDaily.symbol == plan.symbol,
               PositionDaily.trade_date >= start, PositionDaily.trade_date < prior,
               PositionDaily.position_qty > 0, PositionDaily.avg_price_krw > 0,
               PositionDaily.value_krw * 100 > PositionDaily.position_qty * PositionDaily.avg_price_krw * (100 - loss_pct)))
    for day, as_of, is_open in rows:
        settled = as_of.astimezone(KST)
        if (is_open if is_open is not None else day.weekday() < 5) and settled.date() == day and settled.time() >= time(15, 30):
            return True
    return False


def can_sell(account):
    return account.auto_sell_enabled and account.connection_status == "connected" and not brokers.orders_blocked(account.broker)


def advance(db, plan, day, last, moment, discount):
    from . import executor
    local = moment.astimezone(KST)
    if not time(9) <= local.time() < time(15, 30):
        return
    rule = dict(plan.close_stop)
    today = local.date()
    # Observe each settled close once. Only the immediately preceding session can create an order.
    if rule.get("checked_on") != today.isoformat():
        prior = previous_session(db, today)
        activated = datetime.fromisoformat(rule["enabled_at"])
        if datetime.combine(prior, time(15, 30), KST) < activated:
            return
        ledger = db.get(AccountDaily, (plan.account_id, prior))
        if not ledger:
            return
        observed = ledger.as_of.astimezone(KST)
        if observed.date() != prior or observed.time() < time(15, 30):
            return
        row = db.get(PositionDaily, (plan.account_id, prior, plan.symbol))
        if not row or row.position_qty <= 0:
            if plan.profit_guard or plan.version_id:
                plan.close_stop = None
            else:
                executor.close(db, plan, "manual")
            return
        if row.avg_price_krw <= 0 or row.value_krw <= 0:
            return
        loss_pct = Decimal(str(rule["loss_pct"]))
        checked = date.fromisoformat(rule["checked_on"]) if rule.get("checked_on") else today
        if rule.get("breached") and checked < prior and recovered_during_gap(db, plan, checked, prior, loss_pct):
            rule["breached"] = False
        threshold = row.avg_price_krw * (100 - loss_pct) / 100
        breach = row.value_krw / row.position_qty <= threshold
        signal = breach and not rule.get("breached", False)
        rule.update(checked_on=today.isoformat(), breached=breach, pending=signal)
        if signal:
            rule.pop("retry_left", None)
            rule.update(signal_date=prior.isoformat(), snapshot_at=ledger.as_of.isoformat(),
                        base_qty=row.position_qty, target_qty=row.position_qty * rule["sell_pct"] // 100,
                        mark=float(row.value_krw / row.position_qty), order_day=today.isoformat())
            executor.event(db, plan, "close_stop_signal", signal_date=rule["signal_date"], qty=rule["target_qty"])
        plan.close_stop = rule
    if not rule.get("pending") or day is None or day.day != today or last < 0:
        return
    slots = (day.traded() & (day.volume > 0)).nonzero()[0]
    recent = [s for s in slots if last - 1 <= s <= last]
    if not recent:
        return
    slot = recent[-1]
    price = float(day.close[slot])
    if not isfinite(price) or price <= 0 or abs(price / rule["mark"] - 1) > 0.31:
        return
    if price < rule["mark"] * 0.72 and day.high[slot] == day.low[slot]:
        return
    qty = available_quantity(db, plan, moment)
    if qty is None:
        return
    if qty <= 0:
        plan.close_stop = {**rule, "pending": False}
        executor.event(db, plan, "close_stop_skipped", reason="nothing_sellable")
        return
    account = db.get(Account, plan.account_id)
    if not can_sell(account) or executor.control(db).halted:
        return
    if not plan.profit_guard and not plan.version_id:
        # This plan follows the account holding, including purchases made since activation.
        snapshot = sync.latest_snapshot(db, plan.account_id)
        pos = next(p for p in snapshot.positions if p.symbol == plan.symbol)
        if pos.avg_price_krw > 0:
            plan.bought_krw += pos.position_qty * pos.avg_price_krw - plan.held_qty * plan.avg_entry_krw
            plan.avg_entry_krw, plan.held_qty = pos.avg_price_krw, pos.position_qty
    intent = executor.new_intent(db, plan, "exit", qty, floor_price(price * (1 - discount)),
                                 reason=REASON, expected_price=price)
    if intent:
        intent.created_at = moment
        plan.close_stop = {**rule, "pending": False}
        db.flush()
        executor.send(db, intent.intent_id)
