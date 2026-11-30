"""Fills the fake-broker server (tests.fake_server, port 8001) with an account and history, for looking at the screens.

    ./run.sh python -m tests.seed_demo      # user "investor", password "long-enough-password"
"""
import os

os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

from datetime import datetime, timedelta, timezone

import httpx

from app.db import session_factory
from app.models import AccountDaily, JournalDay, PositionDaily, Stock, WatchGroup, WatchItem

KST = timezone(timedelta(hours=9))
STOCKS = [("005930", "삼성전자"), ("000660", "SK하이닉스"), ("005380", "현대차"), ("035420", "NAVER"), ("033780", "KT&G"), ("009150", "삼성전기"), ("373220", "LG에너지솔루션"), ("006400", "삼성SDI")]

if __name__ == "__main__":
    with httpx.Client(base_url="http://127.0.0.1:8001/api") as http:
        http.post("/users", json={"username": "investor", "password": "long-enough-password"}).raise_for_status()
        account = int(http.post("/accounts", json={"broker": "kiwoom", "account_alias": "키움 주계좌", "app_key": "good-key", "app_secret": "good-secret"}).json()["account_id"])
        http.post(f"/accounts/{account}/sync-runs").raise_for_status()
    today = datetime.now(KST).date()
    with session_factory()() as db:
        # The first balance sync may already have listed some of these stocks.
        for symbol, name in STOCKS:
            db.merge(Stock(symbol=symbol, name=name, market="KOSPI"))
        for n in range(1, 60):
            day = today - timedelta(days=n)
            if day.weekday() >= 5:
                continue
            drift = (n * 37) % 11 - 5
            db.merge(AccountDaily(account_id=account, trade_date=day, equity_krw=7_478_000 - n * 9_000 + drift * 20_000, cash_krw=2_400_000, as_of=datetime.now(KST)))
            for symbol, name, qty, cost, price in (("005930", "삼성전자", 24, 81500, 84500), ("000660", "SK하이닉스", 8, 234000, 245000), ("005380", "현대차", 5, 221000, 218000)):
                close = price - n * 150 + drift * 400
                db.merge(PositionDaily(account_id=account, trade_date=day, symbol=symbol, name=name, position_qty=qty, avg_price_krw=cost, close_price_krw=close, value_krw=qty * close, valuation_pnl_krw=qty * (close - cost)))
        last = today - timedelta(days=1 if today.weekday() else 3)
        db.add(JournalDay(user_id=1, trade_date=last, status="saved", content={"memo": "<p>룰 보강이 필요하다</p><p>살 때는 사고, 평단가보다 떨어지면 이상 신호다.</p>", "per_stock": {"005930#a#b": {"sell_point": "너무 일찍 팖"}}}))
        db.add(JournalDay(user_id=1, trade_date=last - timedelta(days=1 if last.weekday() else 3), status="draft", content={"memo": "추격 매수를 줄인다", "format": "text"}))
        for order, (name, symbols) in enumerate((("반도체 대형", ["005930", "000660", "009150"]), ("2차전지", ["373220", "006400"]), ("자동차", ["005380"]))):
            group = WatchGroup(user_id=1, name=name, sort_order=order)
            group.items = [WatchItem(symbol=s, name=dict(STOCKS)[s], sort_order=i, registered_price_krw={"005930": 80000, "000660": 251000, "005380": 210000}.get(s)) for i, s in enumerate(symbols)]
            db.add(group)
        db.commit()
    print("seeded")
