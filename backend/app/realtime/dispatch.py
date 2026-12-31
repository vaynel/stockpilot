"""Only the event loop owns strategy state. The workers own their database sessions."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, time as wall_time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import select

from .. import sync
from ..brokers import BrokerError, latency
from ..brokers.base import KST
from ..db import session_factory
from ..models import Account, DaytradeConfig, DaytradeEvent, OrderIntent, Strategy, StrategyVersion, TradePlan
from ..trading import auction, executor, reasons
from ..trading.ticks import floor_price
from .engine import OrBreakoutEngine, SignalEvent, SymbolState

if TYPE_CHECKING:
    from .runner import ActiveAssignmentSpec

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Signal:
    config_id: int
    revision: datetime
    mode: str
    spec: ActiveAssignmentSpec
    event: SignalEvent
    day: date
    chase_pct: float
    trace: latency.Trace
    reserved_exit: int | None = None


@dataclass(frozen=True)
class Position:
    plan_id: int
    state: str
    qty: int
    avg: float
    high: float
    stop_pct: float
    trail_pct: float
    exit_pending: bool
    exit_rejected: bool = False


def _position(plan: TradePlan, exit_pending: bool) -> Position:
    return Position(plan.plan_id, plan.state, plan.held_qty, float(plan.avg_entry_krw or 0),
                    float(plan.highest_krw or 0), float(plan.stop_pct), float(plan.trail_pct), exit_pending)


def _pending_exits(db, plans) -> set[int]:
    return set(db.scalars(select(OrderIntent.plan_id).where(OrderIntent.plan_id.in_(plans),
                      OrderIntent.purpose == "exit", OrderIntent.status.in_(executor.LIVE))))


def _entry(db, job: Signal):
    ev, spec = job.event, job.spec
    cfg = db.get(DaytradeConfig, job.config_id)
    if not cfg or not cfg.enabled or cfg.mode != "live" or cfg.updated_at != job.revision:
        return None, None, "assignment_off"
    age = time.monotonic() - job.trace.origin
    if age >= executor.ENTRY_LIFE.total_seconds():
        return None, None, "entry_expired"
    ver = db.get(StrategyVersion, spec.version_id)
    strat = db.get(Strategy, ver.strategy_id) if ver else None
    if not ver or ver.status != "passed" or not strat or strat.archived_at is not None:
        return None, None, "version_not_passed"
    ceiling = ev.trigger_price * (1.0 + job.chase_pct / 100.0)
    plan = TradePlan(
        account_id=spec.account_id, assignment_id=spec.assignment_id, version_id=spec.version_id,
        trade_date=job.day, symbol=ev.symbol, name=ev.name,
        budget_krw=Decimal(str(round(spec.budget_krw / max(1, spec.max_positions)))),
        stop_pct=Decimal(str(round(ev.stop_pct, 3))), trail_pct=Decimal(str(round(ev.trail_pct, 3))),
        exit_time=str(spec.params.get("exit_time", "15:20")), hold_days=int(spec.params.get("hold_days", 0) or 0),
        line_price_krw=Decimal(str(ev.trigger_price)), chase_limit_krw=Decimal(str(floor_price(ceiling))),
    )
    db.add(plan)
    db.flush()
    price = floor_price(min(ceiling, ev.quoted_price * 1.003))
    # Queueing must not extend the original signal's lifetime.
    intent = executor.new_intent(db, plan, "entry", ev.qty, price, expected_price=ev.quoted_price,
                                 why=reasons.for_entry(db, plan, ev.reason, line=ev.trigger_price),
                                 created_at=plan.created_at - timedelta(seconds=age))
    return plan, intent, "duplicate_plan" if not intent else ""


def _exit(db, job: Signal, plan_id: int | None):
    ev = job.event
    if not plan_id:
        return None, None, "no_entry"
    executor._lock(db, job.spec.account_id)
    plan = db.get(TradePlan, plan_id, populate_existing=True)
    if (not plan or plan.account_id != job.spec.account_id or plan.symbol != ev.symbol
            or plan.trade_date != job.day or plan.version_id != job.spec.version_id
            or plan.assignment_id != job.spec.assignment_id):
        return None, None, "no_entry"
    if job.reserved_exit:
        intent = db.get(OrderIntent, job.reserved_exit)
        if intent and intent.plan_id == plan_id and intent.purpose == "exit":
            return plan, intent, ""
        return plan, None, "no_entry"
    if plan.state == "waiting":
        # Do not leave a held buy behind after its stop fired.
        pending = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == plan_id, OrderIntent.purpose == "entry",
                                                      OrderIntent.status.in_(executor.LIVE)).with_for_update())
        if not pending or pending.status in executor.UNSENT:
            executor.close(db, plan, "expired")
            return plan, None, "entry_withdrawn"
    if plan.state in ("closed", "exiting"):
        return plan, None, "plan_closed" if plan.state == "closed" else "exit_pending"
    # This is an upper bound until fills arrive. Only gate() may authorize a sell.
    # The closing sale rests in the call auction. Its limit is only a floor: the match gives every order the same price.
    discount = auction.AUCTION_SELL_DISCOUNT if ev.reason == "time_1520" else 0.005
    intent = executor.new_intent(db, plan, "exit", plan.held_qty or ev.qty, floor_price(ev.quoted_price * (1 - discount)),
                                 reason=ev.reason, expected_price=ev.quoted_price,
                                 why=reasons.for_exit(db, plan, ev.reason, level=ev.trigger_price))
    return plan, intent, "exit_pending" if not intent else ""


def _reserve_exit(job: Signal, plan_id: int | None) -> int | None:
    """Persist an exit even while the account worker is waiting for another HTTP response."""
    with session_factory()() as db:
        if not plan_id:
            plan_id = db.scalar(select(TradePlan.plan_id).where(
                TradePlan.account_id == job.spec.account_id, TradePlan.assignment_id == job.spec.assignment_id,
                TradePlan.trade_date == job.day, TradePlan.version_id == job.spec.version_id,
                TradePlan.symbol == job.event.symbol, TradePlan.state.in_(executor.OPEN_STATES)))
        _, intent, _ = _exit(db, job, plan_id)
        db.commit()
        return intent.intent_id if intent else None


def execute(job: Signal, plan_id: int | None) -> Position | None:
    """No live engine objects or SQLAlchemy sessions cross a thread boundary."""
    ev = job.event
    plan = None
    skip = ""
    qty = ev.qty
    with latency.timing(job.trace), session_factory()() as db:
        job.trace.mark("worker")
        if job.mode == "live" and ev.kind in ("entry", "exit"):
            if ev.kind == "entry":
                plan, intent, skip = _entry(db, job)
            else:
                plan, intent, skip = _exit(db, job, plan_id)
            db.commit()
            job.trace.mark("intent_committed")
            if intent:
                status = executor.send(db, intent.intent_id)
                db.refresh(intent)
                db.refresh(plan)
                qty = intent.qty
                if status not in ("accepted", "done", "sending", "unknown"):
                    skip = status if status == "rejected" else intent.hold_reason or status
        result = _position(plan, plan.plan_id in _pending_exits(db, [plan.plan_id])) if plan else None
        if result and ev.kind == "exit" and skip == "rejected":
            result = replace(result, exit_rejected=True)
        simulated = job.mode == "shadow" and ev.kind in ("entry", "exit")
        slip = None
        if simulated and ev.trigger_price > 0 and ev.quoted_price > 0:
            direction = 1 if ev.kind == "entry" else -1
            slip = round(direction * (ev.quoted_price - ev.trigger_price) / ev.trigger_price * 10000, 2)
        db.add(DaytradeEvent(
            config_id=job.config_id, trade_date=job.day, symbol=ev.symbol, name=ev.name, mode=job.mode,
            event_type="skip" if skip else ev.kind, reason=skip or ev.reason,
            trigger_price_krw=Decimal(str(ev.trigger_price)), quoted_price_krw=Decimal(str(ev.quoted_price)),
            fill_price_krw=Decimal(str(ev.quoted_price)) if simulated else None,
            slippage_bps=Decimal(str(slip)) if slip is not None else None, qty=0 if skip else qty,
            pnl_krw=Decimal(str(ev.pnl_krw)) if simulated and ev.pnl_krw is not None and ev.kind == "exit" else None,
            return_pct=Decimal(str(ev.return_pct)) if simulated and ev.return_pct is not None and ev.kind == "exit" else None,
            latency_ms=int(job.trace.stages["signal"]),
        ))
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            log.error("daytrade event write failed: %s", type(exc).__name__)
        return result


def _sync_pending(db, account_id: int, plans: set[int], day: date) -> None:
    """Read today's outstanding orders. Skip realized P/L, stock lists and previous days."""
    pending = db.scalars(select(OrderIntent).where(OrderIntent.plan_id.in_(plans),
                         OrderIntent.account_id == account_id, OrderIntent.status == "accepted",
                         OrderIntent.broker_order_date == day)).all()
    waiting = select(OrderIntent.intent_id).join(TradePlan, TradePlan.plan_id == OrderIntent.plan_id).where(
        OrderIntent.plan_id.in_(plans), OrderIntent.account_id == account_id, TradePlan.trade_date == day,
        TradePlan.held_qty > 0, OrderIntent.purpose == "exit", OrderIntent.status == "held",
        OrderIntent.hold_reason.in_(("nothing_sellable", "awaiting_reconcile")))
    needs_balance = db.scalar(waiting.limit(1)) is not None
    if not pending and not needs_balance:
        return
    account = db.get(Account, account_id)
    if not account.credential or account.connection_status != "connected":
        return
    numbers = {i.broker_order_no: i.applied_qty for i in pending}
    api, token = executor._api(db, account)
    rows = api.orders(token, day) if numbers else []
    changes = [o for o in rows if o.order_date == day and o.order_no in numbers
               and (o.filled_qty > numbers[o.order_no] or o.cancelled)]
    if not changes and not needs_balance:
        db.commit()
        return
    # Publish the new sellable amounts before a newly confirmed buy can authorize a sale.
    balance = api.balance(token)
    sync.store_snapshot(db, account, balance)
    for row in changes:
        sync.store_order(db, account, row, day)
    db.commit()
    if changes:
        executor.apply_fills(db, account, plans=plans)
    local = executor.now().astimezone(KST)
    if local.date() != day or not wall_time(9) <= local.time() < wall_time(15, 30):
        return
    # A stop can arrive before the entry fill. Retry only that stored, unsent exit.
    for intent_id in db.scalars(waiting).all():
        executor.send(db, intent_id)


def positions(account_id: int, plans: set[int], day: date) -> list[Position]:
    with session_factory()() as db:
        try:
            _sync_pending(db, account_id, plans, day)
        except BrokerError as exc:
            db.rollback()
            log.warning("daytrade position refresh deferred: %s", exc.code)
        exits = _pending_exits(db, plans)
        return [_position(plan, plan.plan_id in exits) for plan in db.scalars(select(TradePlan).where(
            TradePlan.account_id == account_id, TradePlan.plan_id.in_(plans)).execution_options(populate_existing=True))]


def reconciled(account_id: int, day: date) -> bool:
    with session_factory()() as db:
        try:
            account = db.get(Account, account_id)
            if not account or not account.credential or account.connection_status != "connected":
                return False
            executor.reconcile(db, account)
            api, token = executor._api(db, account)
            rows = api.orders(token, day)
            sync.store_snapshot(db, account, api.balance(token))
            for row in rows:
                if row.order_date == day:
                    sync.store_order(db, account, row, day)
            db.commit()
            executor.apply_fills(db, account)
            return db.scalar(select(OrderIntent.intent_id).where(OrderIntent.account_id == account_id,
                             OrderIntent.status.in_(("unknown", "sending"))).limit(1)) is None
        except Exception as exc:
            log.warning("daytrade recovery incomplete: %s", type(exc).__name__)
            return False


def recover(engines, day: date) -> set[int]:
    """Refresh balances and today's orders before opening live entries after (re)connect."""
    accounts = {spec.account_id for spec, _ in engines}
    blocked = {account_id for account_id in accounts if not reconciled(account_id, day)}
    with session_factory()() as db:
        for spec, eng in engines:
            restore(db, spec, eng, day)
    return blocked


def update_state(state: SymbolState, pos: Position) -> None:
    state.plan_id, state.confirmed_qty = pos.plan_id, pos.qty
    if pos.state == "closed":
        state.state, state.qty = "done", 0
    elif pos.state == "exiting" or pos.exit_pending:
        state.state, state.qty = "exiting", pos.qty
    elif pos.qty and pos.avg:
        state.state, state.qty, state.entry_price = "holding", pos.qty, pos.avg
        state.peak_price = max(state.peak_price or 0, pos.high, pos.avg)
        state.stop_price = round(pos.avg * (1 - pos.stop_pct / 100), 2)
        if pos.trail_pct:
            state.trail_price = round(state.peak_price * (1 - pos.trail_pct / 100), 2)


def carried_of(db, spec: ActiveAssignmentSpec, day: date) -> tuple[int, frozenset[str]]:
    """Open plans bought before `day`: the seats this assignment still fills, and the stocks the account still holds.

    The same plans the executor's gate counts (`_limit_check` by assignment, `duplicate_plan` by account), so the
    engine does not signal an entry the gate would refuse.
    """
    earlier = select(TradePlan).where(TradePlan.account_id == spec.account_id, TradePlan.trade_date < day,
                                      TradePlan.state.in_(executor.OPEN_STATES))
    plans = db.scalars(earlier).all()
    if spec.assignment_id is not None:
        own = [p for p in plans if p.assignment_id == spec.assignment_id]
    else:
        own = [p for p in plans if p.assignment_id is None and p.version_id == spec.version_id]
    seats = sum(1 for p in own if p.state in ("entering", "holding", "exiting"))
    return seats, frozenset(p.symbol for p in plans)


def carried(spec: ActiveAssignmentSpec, day: date) -> tuple[int, frozenset[str]]:
    with session_factory()() as db:
        return carried_of(db, spec, day)


def restore(db, spec: ActiveAssignmentSpec, eng: OrBreakoutEngine, day: date) -> None:
    """Restore live holdings and pending plans before the first tick, including a reconnect."""
    if eng.hold_days > 0:
        eng.carried_seats, eng.carried_symbols = carried_of(db, spec, day)
    for plan in db.scalars(select(TradePlan).where(
        TradePlan.account_id == spec.account_id, TradePlan.assignment_id == spec.assignment_id,
        TradePlan.version_id == spec.version_id, TradePlan.trade_date == day,
        TradePlan.symbol.in_(eng.states)).order_by(TradePlan.plan_id)):
        st = eng.states[plan.symbol]
        update_state(st, _position(plan, plan.plan_id in _pending_exits(db, [plan.plan_id])))
        if plan.state in ("entering", "waiting") and st.state != "exiting":
            intent = db.scalar(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id,
                               OrderIntent.purpose == "entry", OrderIntent.status.in_(executor.LIVE)))
            if intent:
                st.state, st.qty = "holding", intent.qty
                st.entry_price = float(intent.expected_price_krw or intent.limit_price_krw)
            else:
                st.state = "skipped"
        if st.entry_price:
            st.stop_price = st.entry_price * (1 - float(plan.stop_pct) / 100)
            st.peak_price = max(st.peak_price or 0, st.entry_price)
            st.trail_price = st.peak_price * (1 - float(plan.trail_pct) / 100) if plan.trail_pct else None


class Dispatcher:
    """One serial worker per account. Only the event loop mutates the queues and symbol states."""

    def __init__(self, blocked=()):
        self.blocked = set(blocked)
        self.pending: dict[int, list[tuple[Signal, SymbolState]]] = {}
        self.tasks: dict[int, asyncio.Task] = {}
        self.reservations: dict[int, asyncio.Task] = {}
        self.rejected_exits: dict[int, float] = {}
        self.busy: set[int] = set()
        self.generation: dict[int, int] = {}
        self.closing = False

    def submit(self, cfg, spec, engine, ev, day, received: float) -> None:
        trace = latency.Trace(received)
        trace.mark("signal")
        state = engine.states[ev.symbol]
        self.generation[id(state)] = self.generation.get(id(state), 0) + 1
        queue = self.pending.setdefault(spec.account_id, [])
        job = Signal(cfg.config_id, cfg.updated_at, cfg.mode, spec, ev, day, engine.chase_pct, trace)
        if ev.kind == "entry" and cfg.mode == "live":
            state.confirmed_qty = 0
            if spec.account_id in self.blocked:
                state.state, state.qty, state.skip_reason = "skipped", 0, "awaiting_reconcile"
                return
        if ev.kind == "exit" and cfg.mode == "live":
            # A refusal must not trigger a new HTTP request on every subsequent tick.
            if self.rejected_exits.get(state.plan_id, 0) > time.monotonic():
                state.state, state.qty = "holding", state.confirmed_qty or 0
                return
            state.state, state.qty = "exiting", state.confirmed_qty or 0
            # A stop that overtakes an unsent buy withdraws it. An in-flight buy finishes first.
            for i, (prior, other) in enumerate(queue):
                if state is other and prior.event.kind == "entry":
                    queue.pop(i)
                    state.state, state.skip_reason = "skipped", "entry_withdrawn"
                    return
            if any(state is other and prev.event.kind == "exit" for prev, other in queue):
                return
            if spec.account_id in self.tasks and (state.plan_id or id(state) in self.busy):
                self.reservations[id(job)] = asyncio.create_task(asyncio.to_thread(_reserve_exit, job, state.plan_id))
            queue.insert(next((i for i, (prev, _) in enumerate(queue) if prev.event.kind != "exit"), len(queue)), (job, state))
        elif len(queue) >= 40:
            if ev.kind == "entry":
                state.state, state.qty, state.skip_reason = "skipped", 0, "dispatch_overload"
            log.warning("daytrade admission stopped: account queue full")
            return
        else:
            queue.append((job, state))
        if spec.account_id not in self.tasks:
            self.tasks[spec.account_id] = asyncio.create_task(self._drain(spec.account_id))

    async def _drain(self, account_id):
        queue = self.pending[account_id]
        try:
            while queue:
                job, state = queue.pop(0)
                if self.closing and job.event.kind == "entry" and job.mode == "live":
                    state.state, state.qty, state.skip_reason = "skipped", 0, "disconnected"
                    continue
                self.busy.add(id(state))
                try:
                    reservation = self.reservations.pop(id(job), None)
                    if reservation:
                        try:
                            job = replace(job, reserved_exit=await reservation)
                        except Exception as exc:
                            log.warning("exit reservation deferred: %s", type(exc).__name__)
                    pos = await asyncio.to_thread(execute, job, state.plan_id)
                    if pos:
                        update_state(state, pos)
                        if pos.exit_rejected:
                            self.rejected_exits[pos.plan_id] = time.monotonic() + 60
                        if any(other is state and j.event.kind == "exit" for j, other in queue):
                            state.state, state.qty = "exiting", pos.qty
                    elif job.mode == "live" and job.event.kind == "entry":
                        state.state, state.qty, state.skip_reason = "skipped", 0, "entry_blocked"
                except Exception as exc:
                    # Never retry the wire call here. Persistent intents are handled by settle().
                    log.error("daytrade dispatch failed: %s", type(exc).__name__)
                    if job.event.kind == "entry":
                        state.state, state.qty, state.skip_reason = "skipped", 0, "dispatch_failed"
                    elif job.event.kind == "exit":
                        state.state, state.qty = "holding", state.confirmed_qty or job.event.qty
                finally:
                    self.busy.discard(id(state))
        finally:
            self.tasks.pop(account_id, None)

    async def close(self):
        self.closing = True
        await asyncio.gather(*list(self.tasks.values()))

    async def refresh(self, engines, day):
        """Refresh once per account without blocking ticks or racing a new signal."""
        groups = {}
        for sp, eng in engines:
            for state in eng.states.values():
                if state.plan_id and state.state in ("holding", "exiting") and id(state) not in self.busy:
                    groups.setdefault(sp.account_id, {})[state.plan_id] = state

        async def refresh_account(account_id, states):
            versions = {pid: self.generation.get(id(st)) for pid, st in states.items()}
            try:
                result = await asyncio.to_thread(positions, account_id, set(states), day)
            except Exception as exc:
                log.warning("daytrade position refresh failed: %s", type(exc).__name__)
                return
            for pos in result:
                state = states[pos.plan_id]
                if (id(state) not in self.busy and state.plan_id == pos.plan_id and state.state != "done"
                        and versions[pos.plan_id] == self.generation.get(id(state))
                        and not any(other is state for _, other in self.pending.get(account_id, ()))):
                    update_state(state, pos)

        await asyncio.gather(*(refresh_account(account_id, states) for account_id, states in groups.items()))
