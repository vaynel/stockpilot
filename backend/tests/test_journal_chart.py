"""The journal's chart: a day's minute bars of one stock with the investor's own fills on them."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app.db import session_factory
from app.market import bars, feed
from app.models import Account, DailyBar, Fill, MarketDailyBar, RealizedMatch
from tests.test_accounts import KIWOOM
from tests.test_backtest import breakout_day

KST = timezone(timedelta(hours=9))


def fill(db, account_id, clock, side, qty, price, symbol="035420"):
    at = datetime.fromisoformat(f"2026-11-30T{clock}:00").replace(tzinfo=KST)
    db.add(Fill(account_id=account_id, fill_key=f"{symbol}-{clock}-{side}", executed_at=at, symbol=symbol, name="NAVER", side=side, qty=qty, price_krw=Decimal(price), amount_krw=Decimal(price) * qty, source="broker", granularity="fill"))


def test_chart_reads_the_broker_when_no_bars_are_stored_and_lays_the_fills_on_them(signed_in, fake, monkeypatch):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    with session_factory()() as db:
        assert db.get(Account, account)
        fill(db, account, "11:44", "buy", 1, 164600)
        fill(db, account, "13:28", "sell", 2, 164500)
        fill(db, account, "10:00", "buy", 3, 100, symbol="005930")
        db.commit()
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [])
    stored = []
    monkeypatch.setattr(feed, "store", lambda rows, client=None: stored.append(rows) or 0)
    fake.kiwoom_bars = {"035420": [("0900", 164000, 164200, 163900, 164100, 10), ("1144", 164500, 164700, 164400, 164600, 20), ("1545", 1, 1, 1, 1, 1)]}
    chart = signed_in.get("/api/journal/days/2026-11-30/chart", params={"symbol": "035420"}).json()
    assert (chart["symbol"], chart["name"], chart["source"]) == ("035420", "NAVER", "broker")
    # Bars outside the regular session are left out.
    assert chart["bars"] == [{"time": "09:00", "open": 164000, "high": 164200, "low": 163900, "close": 164100, "volume": 10}, {"time": "11:44", "open": 164500, "high": 164700, "low": 164400, "close": 164600, "volume": 20}]
    # Only this stock's fills, in the order they happened.
    assert [(f["time"], f["side"], f["qty"], f["price_krw"]) for f in chart["fills"]] == [("11:44", "buy", 1, 164600), ("13:28", "sell", 2, 164500)]
    assert stored and "035420" in stored[0]                       # what was read is kept for the next visit
    # Stored bars are used when there are some, and the broker is not asked.
    day = breakout_day(datetime(2026, 11, 30).date())
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [day])
    fake.calls.clear()
    again = signed_in.get("/api/journal/days/2026-11-30/chart", params={"symbol": "035420"}).json()
    assert again["source"] == "stored" and len(again["bars"]) == bars.SLOTS and again["bars"][0]["time"] == "09:00" and ("kiwoom", "ka10080") not in fake.calls
    # No bars anywhere: the fills still come.
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [])
    fake.kiwoom_bars = {}
    none = signed_in.get("/api/journal/days/2026-11-30/chart", params={"symbol": "035420"}).json()
    assert (none["source"], none["bars"], len(none["fills"])) == (None, [], 2)


def test_the_chart_of_either_day_holds_the_whole_trade_and_not_the_next_one(signed_in, fake, monkeypatch):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    with session_factory()() as db:
        def add(day, side, qty, price, **extra):
            db.add(Fill(**{"account_id": account, "fill_key": f"{day}-{side}-{qty}-{extra.get('granularity')}", "symbol": "035420", "name": "NAVER", "side": side, "qty": qty,
                           "executed_at": datetime.fromisoformat(f"2026-11-{day}T10:00:00").replace(tzinfo=KST), "price_krw": Decimal(price),
                           "amount_krw": Decimal(price) * qty, "source": "broker", "granularity": "single", **extra}))
        add("02", "buy", 1, 90), add("02", "sell", 1, 95)      # done in a day
        add("10", "buy", 2, 100), add("12", "buy", 1, 110)     # bought twice, sold twice
        add("17", "sell", 1, 120), add("20", "sell", 2, 130)
        add("25", "buy", 5, 140)                                # still held
        db.add(DailyBar(symbol="035420", trade_date=date(2026, 11, 11), open_krw=1, high_krw=1, low_krw=1, close_krw=105, volume=1, turnover_krw=1))
        for day, close in ((11, 999), (13, 108)):  # its own daily bar comes first, the other table fills the rest
            db.add(MarketDailyBar(symbol="035420", trade_date=date(2026, 11, day), open_krw=1, high_krw=1, low_krw=1, close_krw=close, volume=1, turnover_krw=1, adjusted=True))
        db.commit()
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [breakout_day(start)])
    read = lambda day: signed_in.get(f"/api/journal/days/2026-11-{day}/chart", params={"symbol": "035420"}).json()
    assert read("02")["trade"] is None
    for day in ("10", "12", "17", "20"):
        trade = read(day)["trade"]
        assert [(f["date"][-2:], f["side"], f["qty"]) for f in trade["fills"]] == [("10", "buy", 2), ("12", "buy", 1), ("17", "sell", 1), ("20", "sell", 2)]
        assert (trade["open"], trade["unbought"]) == (False, False)
        assert trade["closes"] == [{"date": "2026-11-11", "close": 105}, {"date": "2026-11-13", "close": 108}]
    held = read("25")["trade"]
    assert len(held["fills"]) == 1 and held["open"]


def test_holding_history_says_how_long_it_was_held_and_how_far_the_price_went(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])

    def add(day, side, qty, price):
        with session_factory()() as db:
            db.add(Fill(account_id=account, fill_key=f"{day}-{side}", symbol="035420", name="NAVER", side=side, qty=qty, source="broker", granularity="single",
                        executed_at=datetime.fromisoformat(f"2026-11-{day}T10:00:00").replace(tzinfo=KST), price_krw=Decimal(price), amount_krw=Decimal(price) * qty))
            db.commit()

    def held(**params):
        found = signed_in.get("/api/positions/035420/history", params=params).json()["held"]
        return found and {**found, "first_price": float(found["first_price"]), "last_price": found["last_price"] and float(found["last_price"])}

    assert held() is None
    with session_factory()() as db:
        for day, close in ((9, 10), (10, 105), (11, 130), (12, 90), (13, 120), (16, 500)):
            db.add(MarketDailyBar(symbol="035420", trade_date=date(2026, 11, day), open_krw=1, high_krw=1, low_krw=1, close_krw=close, volume=1, turnover_krw=1, adjusted=True))
        db.commit()
    add("02", "buy", 1, 50), add("03", "sell", 1, 60)       # an earlier trade is not part of the holding
    add("10", "buy", 2, 100), add("11", "buy", 1, 125), add("12", "sell", 1, 95)
    now = held()
    assert (now["since"], now["until"], now["first_price"], now["last_price"]) == ("2026-11-10", None, 100, None)
    assert now["high"] == {"date": "2026-11-16", "close": 500} and now["low"] == {"date": "2026-11-12", "close": 90}
    add("13", "sell", 2, 118)
    done = held()
    assert (done["since"], done["until"], done["last_price"], done["high"]["close"]) == ("2026-11-10", "2026-11-13", 118, 130)
    # The period of the chart does not change what the holding was.
    assert held(start="2026-11-12", end="2026-11-12") == done


def test_profit_of_a_trade_reads_the_broker_and_falls_back_to_the_fills(signed_in, monkeypatch):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [breakout_day(start)])

    def trade(day, side, qty, price):
        with session_factory()() as db:
            db.add(Fill(account_id=account, fill_key=f"{day}-{side}", symbol="035420", name="NAVER", side=side, qty=qty, source="broker", granularity="single",
                        executed_at=datetime.fromisoformat(f"2026-11-{day}T10:00:00").replace(tzinfo=KST), price_krw=Decimal(price), amount_krw=Decimal(price) * qty))
            db.commit()

    def reported(day, qty, entry, net):
        with session_factory()() as db:
            db.add(RealizedMatch(account_id=account, symbol="035420", entry_source="unknown", exit_source="unknown", method="unknown", qty=qty, entry_price_krw=entry, exit_price_krw=1,
                                 exit_at=datetime.fromisoformat(f"2026-11-{day}T15:30:00").replace(tzinfo=KST), gross_pnl_krw=net, net_pnl_krw=net))
            db.commit()

    journal = lambda day: signed_in.get(f"/api/journal/days/2026-11-{day}/chart", params={"symbol": "035420"}).json()["profit"]
    whole = lambda: signed_in.get("/api/positions/035420/history").json()["profit"]
    trade("02", "buy", 10, 1000), trade("03", "sell", 10, 1100)
    # Not reported by the broker yet: the difference of the fills, before costs.
    assert journal("02") == {"total_krw": 1000, "return_pct": 10.0, "realized_krw": 1000, "valuation_krw": None, "after_costs": False, "left_out_qty": 0}
    reported("03", 10, 1000, 970)
    assert journal("02") == journal("03") == {"total_krw": 970, "return_pct": 9.7, "realized_krw": 970, "valuation_krw": None, "after_costs": True, "left_out_qty": 0}
    # A second trade has its own figure, and the stock has the sum of both.
    trade("10", "buy", 5, 2000), trade("11", "sell", 5, 1800)
    reported("11", 5, 2000, -1030)
    assert (journal("11")["total_krw"], journal("03")["total_krw"]) == (-1030, 970)
    assert (float(whole()["total_krw"]), whole()["trades"], whole()["after_costs"]) == (-60, 2, True)
    # More was sold than was bought here: the part without a record is left out and counted.
    trade("16", "buy", 3, 1000), trade("17", "sell", 5, 1000)
    reported("17", 3, 1000, -9)
    assert (journal("17")["total_krw"], journal("17")["left_out_qty"]) == (-9, 2)
    # Held, but not in any balance that was read: its worth is not known, so the total is not claimed.
    trade("20", "buy", 1, 1000)
    assert (journal("20")["total_krw"], journal("20")["realized_krw"]) == (None, None)


def test_a_sale_without_its_buy_says_so(signed_in, fake, monkeypatch):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    with session_factory()() as db:
        fill(db, account, "10:00", "sell", 3, 100)
        db.commit()
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [breakout_day(start)])
    trade = signed_in.get("/api/journal/days/2026-11-30/chart", params={"symbol": "035420"}).json()["trade"]
    assert trade["unbought"] and not trade["open"] and len(trade["fills"]) == 1
