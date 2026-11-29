"""One-time import of one investor's history from the MyFin database.

    ./run.sh python -m app.import_myfin --myfin-user 1 --user hyun            # shows what would be imported
    ./run.sh python -m app.import_myfin --myfin-user 1 --user hyun --apply    # imports

Only the rows of that one MyFin user are read. Every imported row carries an import_key or a natural key,
so a second run updates the same rows and adds nothing twice. MyFin is only read, never written.
"""
import argparse
import os
from collections import Counter
from datetime import timedelta, timezone
from decimal import Decimal

from sqlalchemy import Connection, create_engine, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .brokers.base import digits
from .db import session_factory
from .models import Account, AccountDaily, Fill, JournalDay, Order, PositionDaily, RealizedMatch, Stock, User, WatchGroup, WatchItem
from .security import account_key, mask_tail

KST = timezone(timedelta(hours=9))
BROKERS = {"kiwoom": "kiwoom", "korea_investment": "kis"}
ENVIRONMENTS = {"live": "real", "paper": "paper"}
# MyFin kept months-old unfilled orders as SUBMITTED. They ended unfilled at that day's close.
ORDER_STATUS = {"FILLED": "filled", "SUCCESS": "filled", "SUBMITTED": "expired", "CANCELED": "cancelled", "REJECTED": "rejected", "ERROR_API": "send_failed"}
SOURCES = {"MYFIN": "auto", "EXTERNAL": "personal"}
METHODS = {"EXACT_MYFIN": "auto", "EXTERNAL": "personal", "MIXED": "mixed"}


def whole(value, what: str) -> int:
    number = Decimal(value or 0)
    if number != number.to_integral_value():
        raise ValueError(f"{what} is not a whole number of shares: {value}")
    return int(number)


def upsert(db: Session, model, rows: list[dict], keys: list[str]) -> None:
    for start in range(0, len(rows), 500):
        statement = insert(model).values(rows[start:start + 500])
        changed = {c.name: statement.excluded[c.name] for c in model.__table__.columns if c.name not in keys and not c.primary_key}
        db.execute(statement.on_conflict_do_update(index_elements=keys, set_=changed) if changed else statement.on_conflict_do_nothing(index_elements=keys))


def run(source: Connection, db: Session, myfin_user: int, user: User) -> Counter:
    done: Counter = Counter()
    rows = lambda sql, **params: source.execute(text(sql), params).mappings().all()  # noqa: E731

    # Accounts: an account already connected here is matched by its number. Others arrive disconnected, with their history.
    accounts: dict[int, int] = {}
    for a in rows("select id, alias, broker_name, account_number, env_type from user_accounts where user_id = :u and deleted_at is null order by id", u=myfin_user):
        broker, environment = BROKERS.get(a["broker_name"]), ENVIRONMENTS.get(a["env_type"])
        number = digits(a["account_number"])
        if not broker or not environment or len(number) < 8:
            done["accounts skipped"] += 1
            continue
        key = account_key(broker, environment, number[:8])
        account = db.scalar(select(Account).where(Account.user_id == user.user_id, Account.broker == broker, Account.broker_account_key == key))
        if not account:
            account = Account(user_id=user.user_id, broker=broker, environment=environment, broker_account_key=key, account_number_masked=mask_tail(number[:8]),
                              account_alias=(a["alias"] or "").strip() or broker, connection_status="disconnected")
            db.add(account)
            db.flush()
            done["accounts created (disconnected)"] += 1
        else:
            done["accounts matched"] += 1
        accounts[a["id"]] = account.account_id
    ids = list(accounts) or [0]

    stocks = [{"symbol": s["ticker"], "name": s["name"], "market": s["market_type"], "is_trading": s["is_trading"]}
              for s in rows("select distinct on (ticker) ticker, name, market_type, is_trading from stocks where ticker ~ '^[0-9A-Z]{6}$' order by ticker, updated_at desc")]
    upsert(db, Stock, stocks, ["symbol"])
    done["stocks"] = len(stocks)

    orders = []
    for o in rows("select * from orders where account_id = any(:ids) order by id", ids=ids):
        ordered, filled = whole(o["requested_quantity"], "requested_quantity"), whole(o["filled_quantity"], "filled_quantity")
        status = ORDER_STATUS[o["status"]]
        orders.append({
            "account_id": accounts[o["account_id"]], "symbol": o["ticker"], "name": o["stock_name"], "side": o["order_side"].lower(),
            "source": SOURCES.get(o["order_source"], "unknown"), "origin": "myfin", "channel": o["order_channel"] or None,
            "status": "partially_filled" if status == "filled" and 0 < filled < ordered else status, "ordered_at": o["ordered_at"],
            "order_price_krw": o["requested_price"], "order_qty": ordered, "filled_qty": filled, "avg_fill_price_krw": o["filled_price"] if filled else None,
            "filled_at": o["filled_at"], "broker_order_no": o["broker_order_id"], "broker_order_date": o["broker_order_date"], "broker_raw": o["raw_broker_data"],
            "import_key": f"myfin:orders:{o['id']}",
        })
    upsert(db, Order, orders, ["import_key"])
    done["orders"] = len(orders)
    order_ids = {int(key.rsplit(":", 1)[1]): order_id for key, order_id in db.execute(select(Order.import_key, Order.order_id).where(Order.import_key.like("myfin:orders:%")))}
    names = {o["import_key"]: o["name"] for o in orders}

    fills = []
    for f in rows("select * from broker_executions where account_id = any(:ids) order by id", ids=ids):
        fills.append({
            "account_id": accounts[f["account_id"]], "order_id": order_ids.get(f["order_id"]), "fill_key": f["execution_uid"], "executed_at": f["executed_at"],
            "symbol": f["ticker"], "name": names.get(f"myfin:orders:{f['order_id']}"), "side": f["side"].lower(), "qty": whole(f["quantity"], "quantity"),
            "price_krw": f["price"], "amount_krw": f["amount"], "source": SOURCES.get(f["execution_source"], "unknown"),
            "granularity": "order_total" if f["data_quality"] == "BROKER_AGGREGATE" else "single", "broker_raw": f["raw_broker_data"], "import_key": f"myfin:broker_executions:{f['id']}",
        })
    upsert(db, Fill, fills, ["import_key"])
    done["fills"] = len(fills)

    matches = [{
        "account_id": accounts[m["account_id"]], "symbol": m["ticker"], "entry_order_id": order_ids.get(m["entry_order_id"]), "exit_order_id": order_ids.get(m["exit_order_id"]),
        "entry_source": SOURCES.get(m["entry_source"], "unknown"), "exit_source": SOURCES.get(m["exit_source"], "unknown"), "method": METHODS.get(m["attribution_type"], "unknown"),
        "entry_at": m["entry_at"], "exit_at": m["exit_at"], "entry_price_krw": m["entry_price"], "exit_price_krw": m["exit_price"], "qty": whole(m["quantity"], "quantity"),
        "gross_pnl_krw": m["gross_pnl"], "net_pnl_krw": m["net_pnl"], "return_pct": m["return_pct"], "fee_krw": m["fee"] or 0, "tax_krw": m["tax"] or 0,
        "import_key": f"myfin:realized_trade_matches:{m['id']}",
    } for m in rows("select * from realized_trade_matches where account_id = any(:ids) order by id", ids=ids)]
    upsert(db, RealizedMatch, matches, ["import_key"])
    done["realized matches"] = len(matches)

    # The last snapshot of each Korean calendar day is that day's closing state.
    daily = [{"account_id": accounts[d["account_id"]], "trade_date": d["day"], "equity_krw": d["total_balance"], "cash_krw": d["available_balance"], "as_of": d["snapshot_at"]}
             for d in rows("""select distinct on (account_id, (snapshot_at at time zone 'Asia/Seoul')::date)
                                     account_id, (snapshot_at at time zone 'Asia/Seoul')::date as day, total_balance, available_balance, snapshot_at
                              from account_balance_snapshots where account_id = any(:ids) and currency = 'KRW'
                              order by account_id, (snapshot_at at time zone 'Asia/Seoul')::date, snapshot_at desc""", ids=ids)]
    upsert(db, AccountDaily, daily, ["account_id", "trade_date"])
    done["account days"] = len(daily)

    positions = [{"account_id": accounts[p["account_id"]], "trade_date": p["record_date"], "symbol": p["ticker"], "name": p["name"], "position_qty": whole(p["quantity"], "quantity"),
                  "avg_price_krw": p["avg_cost"], "close_price_krw": p["close_price"], "value_krw": p["market_value"], "valuation_pnl_krw": p["unrealized_pnl"]}
                 for p in rows("select * from position_price_history where account_id = any(:ids) and ticker ~ '^[0-9A-Z]{6}$' order by id", ids=ids)]
    upsert(db, PositionDaily, positions, ["account_id", "trade_date", "symbol"])
    done["position days"] = len(positions)

    journals = [{"user_id": user.user_id, "trade_date": j["trade_date"], "content": j["content"] or {}, "trades_snapshot": j["trades_snapshot"],
                 "status": "saved" if j["status"] == "SUBMITTED" else "draft", "created_at": j["created_at"], "updated_at": j["updated_at"], "import_key": f"myfin:daily_review_journals:{j['id']}"}
                for j in rows("select distinct on (trade_date) * from daily_review_journals where user_id = :u order by trade_date, updated_at desc", u=myfin_user)]
    upsert(db, JournalDay, journals, ["user_id", "trade_date"])
    done["journal days"] = len(journals)

    for order, g in enumerate(rows("select id, group_name, created_at from watchlists where user_id = :u order by id", u=myfin_user)):
        group = db.scalar(select(WatchGroup).where(WatchGroup.user_id == user.user_id, WatchGroup.name == g["group_name"]))
        if not group:
            group = WatchGroup(user_id=user.user_id, name=g["group_name"], sort_order=order, created_at=g["created_at"])
            db.add(group)
            db.flush()
        items = [{"group_id": group.group_id, "symbol": i["ticker"], "name": i["name"], "memo": i["memo"], "sort_order": i["sort_order"], "registered_price_krw": i["registered_price"], "added_at": i["added_at"]}
                 for i in rows("""select distinct on (s.ticker) s.ticker, s.name, i.memo, i.sort_order, i.registered_price, i.added_at
                                  from watchlist_items i join stocks s on s.id = i.stock_id where i.watchlist_id = :g order by s.ticker, i.id""", g=g["id"])]
        if items:
            upsert(db, WatchItem, items, ["group_id", "symbol"])
        done["watch groups"] += 1
        done["watch items"] += len(items)
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--myfin-user", type=int, required=True, help="users.id in MyFin")
    parser.add_argument("--user", required=True, help="login name in StockPilot")
    parser.add_argument("--apply", action="store_true", help="store the import. Without it, everything is rolled back.")
    args = parser.parse_args()
    source_engine = create_engine(os.environ["MYFIN_DATABASE_URL"])
    with source_engine.connect() as source, session_factory()() as db:
        source.execute(text("set transaction read only"))
        user = db.scalar(select(User).where(User.login_name == args.user))
        if not user:
            raise SystemExit(f"no StockPilot user named {args.user}")
        done = run(source, db, args.myfin_user, user)
        for name, count in done.items():
            print(f"{name:34} {count}")
        if args.apply:
            db.commit()
            print("imported.")
        else:
            db.rollback()
            print("dry run: nothing was stored. Add --apply to import.")


if __name__ == "__main__":
    main()
