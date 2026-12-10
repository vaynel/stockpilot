from datetime import date, datetime, timedelta, timezone

from app.db import session_factory
from app.models import DailyBar, DartCorp, Disclosure, InvestorDaily, Stock, ThemeDay, ThemeStock, WatchGroup, WatchItem


def test_stock_prices_without_a_holding(signed_in):
    path = "/api/stocks/WATCH1/daily-prices"
    assert signed_in.get(path).status_code == 404
    with session_factory()() as db:
        db.add(Stock(symbol="WATCH1", name="테스트 종목", market="KOSPI"))
        db.commit()
        assert signed_in.get(path).json()["days"] == []
        for i in range(80):
            db.add(DailyBar(symbol="WATCH1", trade_date=date(2020, 1, 1) + timedelta(days=i),
                            open_krw=100+i, high_krw=103+i, low_krw=99+i, close_krw=101+i, volume=200+i, turnover_krw=55000))
        db.commit()
    result = signed_in.get(path).json()
    days = result["days"]
    assert result["name"] == "테스트 종목" and len(days) == 60
    assert days[0]["date"] == "2020-01-21" and days[0]["ma20"] == 111.5
    assert days[-1]["close_krw"] == 180 and days[-1]["volume"] == 279
    selected = signed_in.get(path, params={"start": "2020-01-10", "end": "2020-03-15"}).json()
    assert len(selected["days"]) == 66
    assert selected["days"][0]["date"] == "2020-01-10" and selected["days"][-1]["date"] == "2020-03-15"
    only = signed_in.get(path, params={"start": "2020-01-21", "end": "2020-01-21"}).json()
    assert only["days"] == days[:1] and only["previous_close_krw"] == 120
    assert signed_in.get(path, params={"start": "2010-01-01", "end": "2010-01-03"}).json()["days"] == []
    assert signed_in.get(path, params={"start": "2020-03-15", "end": "2020-01-10"}).status_code == 422


def test_stock_summary_returns_stored_facts(signed_in):
    assert signed_in.get("/api/stocks/NOPE01/summary").status_code == 404
    today = date.today()
    with session_factory()() as db:
        db.add(Stock(symbol="SUM001", name="요약테스트", market="KOSPI"))
        for i in range(65):
            day = today - timedelta(days=90 - i)
            close = 10000 + i * 50
            db.add(DailyBar(symbol="SUM001", trade_date=day, open_krw=close - 20, high_krw=close + 40,
                            low_krw=close - 40, close_krw=close, volume=10000 + i * 100, turnover_krw=close * 10000))
        for i in range(5):
            day = today - timedelta(days=5 - i)
            db.add(InvestorDaily(symbol="SUM001", trade_date=day, close_krw=13000, foreign_qty=500 + i * 100, institution_qty=-200,
                                 foreign_mkrw=120 + i * 10, institution_mkrw=-50))
        db.add(DartCorp(symbol="SUM001", corp_code="00123456", corp_name="요약테스트",
                        checked_at=datetime.now(timezone.utc)))
        db.add(Disclosure(rcept_no="20261210000001", symbol="SUM001", corp_name="요약테스트",
                          report_nm="단일판매 공급계약 체결", filer_name="요약테스트", rcept_dt=today - timedelta(days=2),
                          is_risk=False, risk_words=""))
        db.add(ThemeStock(theme_code="T100", theme_name="반도체", symbol="SUM001", name="요약테스트",
                          seen_on=today - timedelta(days=1)))
        db.add(ThemeDay(trade_date=today - timedelta(days=1), slot="close", theme_code="T100",
                        name="반도체", change_pct=2.45, stock_count=12, rising_count=8, falling_count=4,
                        source="kiwoom", read_at=datetime.now(timezone.utc)))
        db.commit()
    res = signed_in.get("/api/stocks/SUM001/summary")
    assert res.status_code == 200
    body = res.json()
    assert body["symbol"] == "SUM001" and body["name"] == "요약테스트"
    assert body["price"]["bars"] == 65 and body["price"]["returns_pct"]["d20"] is not None
    assert body["technical"]["rsi"]["value"] is not None and len(body["technical"]["rsi"]["series"]) == 60
    assert body["technical"]["macd"]["value_krw"] is not None and len(body["technical"]["macd"]["series"]) == 60
    assert body["supply"]["foreign"]["streak_days"] == 5 and len(body["supply"]["rows"]) == 5
    assert body["themes"]["count"] == 1 and body["themes"]["rows"][0]["name"] == "반도체"
    assert body["disclosures"]["count"] == 1 and body["disclosures"]["rows"][0]["report_nm"] == "단일판매 공급계약 체결"
