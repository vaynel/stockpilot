"""The MyFin import, run against a small copy of the MyFin tables in a schema of the test database."""
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from app.db import engine, session_factory
from app.import_myfin import run
from app.models import Account, Fill, JournalDay, Order, RealizedMatch, User, WatchItem

SOURCE = """
drop schema if exists myfin_src cascade; create schema myfin_src; set local search_path to myfin_src;
create table user_accounts (id int, user_id int, alias text, broker_name text, account_number text, env_type text, deleted_at timestamptz);
create table stocks (id int, ticker text, name text, market_type text, is_trading bool, updated_at timestamptz default now());
create table orders (id int, account_id int, ticker text, stock_name text, order_side text, order_source text, order_channel text, status text, ordered_at timestamptz,
  requested_price numeric, requested_quantity numeric, filled_price numeric, filled_quantity numeric, filled_at timestamptz, broker_order_id text, broker_order_date date, raw_broker_data jsonb);
create table broker_executions (id int, account_id int, order_id int, execution_uid text, executed_at timestamptz, ticker text, side text, quantity numeric, price numeric, amount numeric,
  execution_source text, data_quality text, raw_broker_data jsonb);
create table realized_trade_matches (id int, account_id int, ticker text, entry_order_id int, exit_order_id int, entry_source text, exit_source text, attribution_type text,
  entry_at timestamptz, exit_at timestamptz, entry_price numeric, exit_price numeric, quantity numeric, gross_pnl numeric, net_pnl numeric, return_pct numeric, fee numeric, tax numeric);
create table account_balance_snapshots (account_id int, total_balance numeric, available_balance numeric, currency text, snapshot_at timestamptz);
create table position_price_history (id int, account_id int, ticker text, name text, record_date date, quantity numeric, avg_cost numeric, close_price numeric, market_value numeric, unrealized_pnl numeric);
create table daily_review_journals (id int, user_id int, trade_date date, content jsonb, trades_snapshot jsonb, status text, created_at timestamptz, updated_at timestamptz);
create table watchlists (id int, user_id int, group_name text, created_at timestamptz default now());
create table watchlist_items (id int, watchlist_id int, stock_id int, memo text, sort_order int, registered_price float, added_at timestamptz default now());
insert into user_accounts values (1, 1, '키움증권', 'kiwoom', '1234567811', 'live', null), (2, 1, '한투', 'korea_investment', '8765432101', 'live', null),
  (3, 1, '지운 계좌', 'kiwoom', '0000111122', 'live', now()), (4, 7, '남의 계좌', 'kiwoom', '9999888877', 'live', null);
insert into stocks values (1, '005930', '삼성전자', 'KOSPI', true), (2, 'AAPL', 'Apple', 'NASDAQ', true);
insert into orders values
  (10, 1, '005930', '삼성전자', 'BUY', 'EXTERNAL', '영웅문S#', 'FILLED', '2026-11-02T01:00Z', 80000, 10, 80000, 10, '2026-11-02T01:00Z', '0001', '2026-11-02', '{"ord_no": "0001"}'),
  (11, 1, '005930', '삼성전자', 'SELL', 'MYFIN', 'REST API', 'FILLED', '2026-11-03T01:00Z', 82000, 10, 82000, 4, '2026-11-03T01:00Z', '0002', '2026-11-03', null),
  (12, 1, '005930', '삼성전자', 'BUY', 'EXTERNAL', '영웅문S#', 'SUBMITTED', '2026-11-04T01:00Z', 70000, 5, null, 0, null, '0003', '2026-11-04', null),
  (13, 2, '005930', '삼성전자', 'BUY', 'MYFIN', null, 'ERROR_API', '2026-11-04T01:00Z', 70000, 5, null, 0, null, null, null, null),
  (99, 4, '005930', '삼성전자', 'BUY', 'EXTERNAL', null, 'FILLED', '2026-11-04T01:00Z', 1, 1, 1, 1, null, '0009', '2026-11-04', null);
insert into broker_executions values (20, 1, 10, 'KIWOOM:1:20261102:0001:AGGREGATE', '2026-11-02T01:00Z', '005930', 'BUY', 10, 80000, 800000, 'EXTERNAL', 'BROKER_AGGREGATE', null),
  (21, 1, 11, 'KIWOOM:1:20261103:0002:AGGREGATE', '2026-11-03T01:00Z', '005930', 'SELL', 4, 82000, 328000, 'MYFIN', 'BROKER_AGGREGATE', null),
  (98, 4, 99, 'KIWOOM:4:x', '2026-11-04T01:00Z', '005930', 'BUY', 1, 1, 1, 'EXTERNAL', 'BROKER_AGGREGATE', null);
insert into realized_trade_matches values (30, 1, '005930', 10, 11, 'EXTERNAL', 'MYFIN', 'MIXED', '2026-11-02T01:00Z', '2026-11-03T01:00Z', 80000, 82000, 4, 8000, 7200, 2.25, 100, 700);
insert into account_balance_snapshots values (1, 5000000, 1000000, 'KRW', '2026-11-03T01:00Z'), (1, 5100000, 900000, 'KRW', '2026-11-03T06:30Z'), (1, 5200000, 800000, 'KRW', '2026-11-03T16:00Z');
insert into position_price_history values (40, 1, '005930', '삼성전자', '2026-11-03', 6, 80000, 82000, 492000, 12000), (41, 1, 'AAPL', 'Apple', '2026-11-03', 1, 1, 1, 1, 0);
insert into daily_review_journals values (50, 1, '2026-11-03', '{"memo": "<p>복기</p>"}', '{"fills": []}', 'SUBMITTED', now(), now()), (51, 7, '2026-11-03', '{"memo": "남의 일지"}', null, 'SUBMITTED', now(), now());
insert into watchlists values (60, 1, '반도체 대형'), (61, 7, '남의 그룹');
insert into watchlist_items values (70, 60, 1, '메모', 0, 81000), (71, 61, 1, null, 0, null);
"""


@pytest.fixture
def source(signed_in):
    with engine().connect() as connection:
        with connection.begin():
            connection.execute(text(SOURCE))
        connection.execute(text("set search_path to myfin_src"))
        yield connection
    with engine().begin() as connection:
        connection.execute(text("drop schema if exists myfin_src cascade"))


def test_import_brings_one_investors_history_and_can_run_twice(signed_in, source):
    # The Kiwoom account is already connected here. The KIS account is not.
    connected = signed_in.post("/api/accounts", json={"broker": "kiwoom", "account_alias": "키움 주계좌", "app_key": "good-key", "app_secret": "good-secret"}).json()
    with session_factory()() as db:
        user = db.scalar(select(User))
        first = dict(run(source, db, 1, user))
        db.commit()
        again = dict(run(source, db, 1, user))
        db.commit()
        # A second run finds the accounts of the first and stores the same rows again, not new ones.
        assert first == {**again, "accounts matched": 1, "accounts created (disconnected)": 1} and again["accounts matched"] == 2
        accounts = {a.broker: a for a in db.scalars(select(Account))}
        # The connected account is matched by its number and keeps its name and its key. The other arrives disconnected.
        assert len(accounts) == 2 and str(accounts["kiwoom"].account_id) == connected["account_id"] and accounts["kiwoom"].account_alias == "키움 주계좌"
        assert accounts["kis"].connection_status == "disconnected" and accounts["kis"].credential is None and accounts["kis"].account_number_masked == "••••4321"
        orders = {o.import_key.rsplit(":", 1)[1]: o for o in db.scalars(select(Order))}
        # Another user's order and the order of a deleted account stay behind.
        assert set(orders) == {"10", "11", "12", "13"}
        assert [(orders[k].status, orders[k].source, orders[k].side) for k in ("10", "11", "12", "13")] == [
            ("filled", "personal", "buy"), ("partially_filled", "auto", "sell"), ("expired", "personal", "buy"), ("send_failed", "auto", "buy")]
        assert orders["13"].account_id == accounts["kis"].account_id and orders["10"].broker_raw == {"ord_no": "0001"}
        fills = db.scalars(select(Fill).order_by(Fill.executed_at)).all()
        assert [(f.order_id, f.qty, f.amount_krw, f.granularity, f.name) for f in fills] == [
            (orders["10"].order_id, 10, Decimal(800000), "order_total", "삼성전자"), (orders["11"].order_id, 4, Decimal(328000), "order_total", "삼성전자")]
        match = db.scalar(select(RealizedMatch))
        assert (match.entry_order_id, match.exit_order_id, match.method, match.net_pnl_krw, match.qty) == (orders["10"].order_id, orders["11"].order_id, "mixed", Decimal(7200), 4)
        days = db.execute(text("select trade_date::text, equity_krw, cash_krw from account_daily where account_id = :a order by 1"), {"a": accounts["kiwoom"].account_id}).all()
        # 06:30 UTC is still 3 November in Korea and is that day's last snapshot. 16:00 UTC is already 4 November there.
        assert ("2026-11-03", Decimal(5100000), Decimal(900000)) in days and ("2026-11-04", Decimal(5200000), Decimal(800000)) in days
        assert db.execute(text("select symbol, position_qty from position_daily where trade_date = '2026-11-03'")).all() == [("005930", 6)]
        assert [(j.trade_date.isoformat(), j.content, j.status) for j in db.scalars(select(JournalDay))] == [("2026-11-03", {"memo": "<p>복기</p>"}, "saved")]
        assert [(i.symbol, i.memo, i.registered_price_krw) for i in db.scalars(select(WatchItem))] == [("005930", "메모", Decimal(81000))]
        assert db.execute(text("select symbol from stocks")).all() == [("005930",)]
    # Connecting the KIS account later adopts the imported one: same account, history kept.
    adopted = signed_in.post("/api/accounts", json={"broker": "kis", "account_alias": "한투 계좌", "account_number": "87654321-01", "app_key": "good-key", "app_secret": "good-secret"})
    assert adopted.status_code == 201 and adopted.json()["account_id"] == str(accounts["kis"].account_id) and adopted.json()["connection_status"] == "connected"
    with session_factory()() as db:
        assert db.scalar(select(Order).where(Order.import_key == "myfin:orders:13")).account_id == accounts["kis"].account_id
    assert len(signed_in.get("/api/accounts").json()["accounts"]) == 2
