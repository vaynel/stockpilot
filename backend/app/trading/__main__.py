"""Automatic trading from the command line, for the first orders and for looking at what the plans are doing.

    ./run.sh python -m app.trading status
    ./run.sh python -m app.trading plan --account 3 --symbol 005930 --qty 1 --price 84500
    ./run.sh python -m app.trading settle
    ./run.sh python -m app.trading exit --plan 1 --price 84000
    ./run.sh python -m app.trading cancel --plan 1

`plan` stores a plan made by hand and tries to send its entry order. The same checks apply as to any plan: with the
halt on or the account off, the order is held and nothing is sent. The switches are changed in the web app or its API.
"""
import argparse

from sqlalchemy import select

from ..db import session_factory
from ..models import Account, OrderIntent, Stock, TradePlan
from . import executor
from .ticks import floor_price


def show(db, plan: TradePlan) -> None:
    db.refresh(plan)
    print(f"plan {plan.plan_id} {plan.symbol} {plan.name or ''} state={plan.state} reason={plan.close_reason} held={plan.held_qty} avg={plan.avg_entry_krw} bought={plan.bought_krw} sold={plan.sold_krw}")
    for i in plan.intents:
        print(f"  order {i.intent_id} {i.purpose} {i.side} {i.qty} @ {i.limit_price_krw} status={i.status} hold={i.hold_reason} broker_no={i.broker_order_no} filled={i.applied_qty}")
    for e in plan.events[-8:]:
        print(f"  {e.at:%H:%M:%S} {e.kind} {e.detail or ''}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("settle")
    plan = commands.add_parser("plan")
    plan.add_argument("--account", type=int, required=True)
    plan.add_argument("--symbol", required=True)
    plan.add_argument("--qty", type=int, required=True)
    plan.add_argument("--price", type=int, required=True, help="limit price of the buy order")
    plan.add_argument("--stop", type=float, default=4.0, help="stop distance in percent")
    plan.add_argument("--trail", type=float, default=3.0, help="trailing distance in percent")
    for name in ("exit", "cancel"):
        sub = commands.add_parser(name)
        sub.add_argument("--plan", type=int, required=True)
        if name == "exit":
            sub.add_argument("--price", type=int, required=True, help="limit price of the sell order")
    args = parser.parse_args()
    with session_factory()() as db:
        if args.command == "status":
            switch = executor.control(db)
            db.commit()
            print("halted" if switch.halted else "not halted", switch.reason or "")
            for p in db.scalars(select(TradePlan).where(TradePlan.trade_date == executor.today()).order_by(TradePlan.plan_id)):
                show(db, p)
        elif args.command == "settle":
            ids = {p.account_id for p in db.scalars(select(TradePlan).where(TradePlan.state.in_(executor.OPEN_STATES)))}
            for account in db.scalars(select(Account).where(Account.account_id.in_(ids or {0}))):
                executor.settle(db, account)
            for p in db.scalars(select(TradePlan).where(TradePlan.trade_date == executor.today()).order_by(TradePlan.plan_id)):
                show(db, p)
        elif args.command == "plan":
            stock = db.get(Stock, args.symbol)
            price = floor_price(args.price)
            made = TradePlan(account_id=args.account, trade_date=executor.today(), symbol=args.symbol, name=stock.name if stock else None, budget_krw=price * args.qty,
                             line_price_krw=price, chase_limit_krw=price, stop_pct=args.stop, trail_pct=args.trail)
            db.add(made)
            db.flush()
            executor.event(db, made, "created", by="command line")
            intent = executor.new_intent(db, made, "entry", args.qty, price)
            db.commit()
            print("order", executor.send(db, intent.intent_id) if intent else "refused: another order for this stock is live")
            show(db, made)
        else:
            made = db.get(TradePlan, args.plan)
            if args.command == "exit":
                intent = executor.new_intent(db, made, "exit", made.held_qty, floor_price(args.price), reason="manual")
                db.commit()
                print("order", executor.send(db, intent.intent_id) if intent else "refused: this plan already has a live sell order")
            else:
                for intent in db.scalars(select(OrderIntent).where(OrderIntent.plan_id == made.plan_id, OrderIntent.status == "accepted")):
                    print("cancel", executor.cancel(db, intent))
                db.commit()
            show(db, made)


if __name__ == "__main__":
    main()
