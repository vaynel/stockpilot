"""KRX single-price call auction execution for `auction_overnight` strategies.

The opening exit also sells the positions of a `ws_daytrade` version kept overnight (`hold_days` above 0): the
real-time engine buys them in the afternoon and sends no time exit, and they leave here the next session.

Handles two exact daily windows inside `stockpilot-trader` (`watcher.round_`):
  1. Opening call auction exit (`08:52..08:59 KST`): liquidates yesterday's overnight
     positions with a limit sell order (`-2%` below reference price) so KRX matches them
     at the exact `09:00:00` uniform opening auction price (0bp spread), freeing cash before
     `09:05` swing and `09:30` daytrade strategies start.
  2. Closing call auction entry (`15:22..15:28 KST`): evaluates strictly pre-15:20 intraday
     bars (`09:00..15:19`, zero lookahead), ranks qualifying ETFs by lowest IBS first,
     applies ATR volatility-targeted sizing, and submits a limit buy order (`+1.5%` above
     15:19 close) so KRX matches at the exact `15:30:00` uniform closing auction price.
"""
from __future__ import annotations

import logging
from datetime import datetime, time
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import sync
from ..backtest import service
from ..brokers.base import KST
from ..market import bars, instruments
from ..models import (
    Account,
    AccountTradingSetting,
    OrderIntent,
    Stock,
    Strategy,
    StrategyAssignment,
    StrategyVersion,
    TradePlan,
    WatchGroup,
    WatchItem,
)
from . import executor, planner, reasons, sizing
from .ticks import floor_price

log = logging.getLogger(__name__)

OPEN_AUCTION_START = time(8, 52)
OPEN_AUCTION_END = time(8, 59)
CLOSE_AUCTION_START = time(15, 22)
CLOSE_AUCTION_END = time(15, 28)
AUCTION_BUY_PREMIUM = 0.015
AUCTION_SELL_DISCOUNT = 0.02


def _mode(db: Session, plan: TradePlan) -> str:
    if not plan.version_id:
        return ""
    ver = db.get(StrategyVersion, plan.version_id)
    if not ver:
        return ""
    strat = db.get(Strategy, ver.strategy_id)
    if not strat or not service.STRATEGIES.has(strat.key):
        return ""
    return getattr(service.STRATEGIES[strat.key], "EXECUTION_MODE", "")


def is_auction_plan(db: Session, plan: TradePlan) -> bool:
    return _mode(db, plan) == "auction_overnight"


def sells_at_open(db: Session, plan: TradePlan) -> bool:
    """A plan whose position is sold in the opening call auction of a later session.

    `auction_overnight` plans, and `ws_daytrade` plans kept overnight. A day trade (`hold_days` 0) is not one.
    """
    mode = _mode(db, plan)
    return mode == "auction_overnight" or (mode == "ws_daytrade" and plan.hold_days > 0)


def in_call_auction(local_time: time) -> bool:
    """True while KRX opening or closing single-price call auction holds resting orders.

    The closing match may come up to 30 seconds after 15:30, and the broker's list shows it a little later.
    """
    return in_opening_auction(local_time) or (time(15, 20) <= local_time < time(15, 32))


def in_opening_auction(local_time: time) -> bool:
    """The opening part of `in_call_auction` alone."""
    return time(8, 50) <= local_time <= time(9, 1)


def _has_active_intent(db: Session, plan_id: int, purpose: str) -> bool:
    return (
        db.scalar(
            select(OrderIntent.intent_id)
            .where(OrderIntent.plan_id == plan_id, OrderIntent.purpose == purpose, OrderIntent.status.in_(executor.LIVE))
            .limit(1)
        )
        is not None
    )


def _reference_price(db: Session, plan: TradePlan) -> float:
    snap = sync.latest_snapshot(db, plan.account_id)
    if snap:
        pos = next((p for p in snap.positions if p.symbol == plan.symbol), None)
        if pos and pos.price_krw and float(pos.price_krw) > 0:
            return float(pos.price_krw)
    if plan.avg_entry_krw and float(plan.avg_entry_krw) > 0:
        return float(plan.avg_entry_krw)
    if plan.line_price_krw and float(plan.line_price_krw) > 0:
        return float(plan.line_price_krw)
    return 0.0


def run_opening_exits(db: Session, moment: datetime) -> int:
    """Submits opening call auction sell orders for overnight positions bought on an earlier day."""
    local = moment.astimezone(KST)
    if not (OPEN_AUCTION_START <= local.time() <= OPEN_AUCTION_END):
        return 0
    if executor.control(db).halted or not planner.market_open(db, local.date()):
        return 0

    sent = 0
    today = local.date()
    plans = db.scalars(
        select(TradePlan)
        .where(TradePlan.state == "holding", TradePlan.held_qty > 0, TradePlan.trade_date < today)
        .order_by(TradePlan.plan_id)
    ).all()
    for plan in plans:
        if not sells_at_open(db, plan):
            continue
        if _has_active_intent(db, plan.plan_id, "exit"):
            continue
        if not db.scalar(select(Account.auto_sell_enabled).where(Account.account_id == plan.account_id)):
            continue
        ref_px = _reference_price(db, plan)
        if ref_px <= 0:
            continue
        sell_limit = floor_price(ref_px * (1.0 - AUCTION_SELL_DISCOUNT))
        intent = executor.new_intent(
            db,
            plan,
            "exit",
            int(plan.held_qty),
            sell_limit,
            reason="time",
            expected_price=ref_px,
            why=reasons.for_exit(db, plan, "auction_open"),
        )
        if not intent:
            continue
        executor.event(db, plan, "exit_signal", reason="auction_open", price=ref_px, qty=int(plan.held_qty), limit=sell_limit)
        db.commit()
        executor.send(db, intent.intent_id)
        sent += 1
    return sent


def run_closing_entries(db: Session, feed_, moment: datetime) -> int:
    """Evaluates pre-15:20 intraday IBS signals and submits closing call auction buy orders."""
    local = moment.astimezone(KST)
    if not (CLOSE_AUCTION_START <= local.time() <= CLOSE_AUCTION_END):
        return 0
    if executor.control(db).halted or not planner.market_open(db, local.date()):
        return 0

    today = local.date()
    entered = 0
    assignments = db.scalars(
        select(StrategyAssignment)
        .where(StrategyAssignment.enabled, StrategyAssignment.universe == "watch_group")
        .order_by(StrategyAssignment.assignment_id)
    ).all()

    for assignment in assignments:
        setting = db.get(AccountTradingSetting, assignment.account_id)
        version = db.get(StrategyVersion, assignment.version_id)
        if not (setting and setting.auto_enabled) or not version or version.status != "passed":
            continue
        if executor.open_stop(db, assignment.account_id):
            continue
        strat = db.get(Strategy, version.strategy_id)
        if not strat or not service.STRATEGIES.has(strat.key):
            continue
        module = service.STRATEGIES[strat.key]
        if getattr(module, "EXECUTION_MODE", "") != "auction_overnight":
            continue

        params = module.Params(**version.params)
        group = db.get(WatchGroup, assignment.watch_group_id) if assignment.watch_group_id else None
        if not group:
            continue

        # Respect open slot limit for this assignment (including orders already sent in this window).
        open_count = db.scalars(
            select(TradePlan.plan_id).where(
                TradePlan.assignment_id == assignment.assignment_id,
                TradePlan.state.in_(executor.OPEN_STATES),
            )
        ).all()
        slots_left = max(0, assignment.max_positions - len(open_count))
        if slots_left <= 0:
            continue

        taken = planner.taken(db, assignment, today)
        items = db.scalars(select(WatchItem).where(WatchItem.group_id == group.group_id).order_by(WatchItem.symbol)).all()
        candidates_syms: list[tuple[str, str]] = []
        for it in items:
            if it.symbol in taken:
                continue
            stock = db.get(Stock, it.symbol)
            name = stock.name if stock else it.symbol
            if planner.restricted(stock) or instruments.is_rate_product(name):
                continue
            candidates_syms.append((it.symbol, name))

        if not candidates_syms:
            continue

        syms_only = [s for s, _ in candidates_syms]
        feed_.refresh(syms_only, moment, full=set(syms_only))

        scored: list[tuple[float, str, str, float, float]] = []  # (score, sym, name, c1519, vscale)
        for sym, name in candidates_syms:
            day = feed_.bars_of(sym)
            if day is None:
                continue
            past = feed_.history(sym)
            if any(bars.breaks(past)[-module.history_days(params) :]):
                continue
            sig = module.find_entry(day, past, params)
            if sig is None:
                continue
            sc = float(module.entry_score(day, past, params)) if hasattr(module, "entry_score") else 0.0
            vscale = float(module.vol_scale(past, params)) if hasattr(module, "vol_scale") else 1.0
            scored.append((sc, sym, name, float(sig[1]), vscale))

        scored.sort(key=lambda x: (-x[0], x[1]))
        total_budget = float(sizing.budget(db, assignment))
        max_order = float(sizing.max_order(db, setting))

        for sc, sym, name, c1519, vscale in scored[:slots_left]:
            premium = min(float(params.chase_pct) / 100.0, AUCTION_BUY_PREMIUM)
            buy_limit = floor_price(c1519 * (1.0 + premium))
            slot_budget = min(max_order, total_budget / max(1, assignment.max_positions)) * max(0.0, min(1.0, vscale))
            qty = int(slot_budget // buy_limit) if buy_limit > 0 else 0
            if qty <= 0:
                continue
            plan = TradePlan(
                account_id=assignment.account_id,
                assignment_id=assignment.assignment_id,
                version_id=version.version_id,
                trade_date=today,
                symbol=sym,
                name=name,
                budget_krw=Decimal(str(round(slot_budget))),
                stop_pct=Decimal(str(round(float(params.stop_min), 3))),
                trail_pct=Decimal("0"),
                exit_time=params.exit_time,
                hold_days=params.hold_days,
                line_price_krw=Decimal(str(round(c1519, 2))),
                chase_limit_krw=Decimal(str(buy_limit)),
            )
            db.add(plan)
            db.flush()
            executor.event(db, plan, "signal", mode="auction_close", score=round(sc, 4), price=c1519, qty=qty, vscale=round(vscale, 3))
            intent = executor.new_intent(db, plan, "entry", qty, buy_limit, expected_price=c1519, why=reasons.for_entry(db, plan, "auction_close", score=sc))
            db.commit()
            if intent:
                executor.send(db, intent.intent_id)
                entered += 1
    return entered
