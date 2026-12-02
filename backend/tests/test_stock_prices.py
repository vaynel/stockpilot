from datetime import date, timedelta

from app.db import session_factory
from app.models import DailyBar, Stock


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
