"""Market research collection with the same connected accounts and mock transport as live quote tests."""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.brokers import Kiwoom, Kis, pacing
from app.brokers.base import KST
from app.db import session_factory
from app.market import market_daily as market
from app.models import DailyBar, DartCorp, InvestorDaily, MarketDailyBar, MarketDay, Stock
from tests.test_accounts import KIS, KIWOOM

LAST = date(2026, 12, 21)  # Monday
FIRST = date(2026, 12, 18)


def clock(stamp):
    return datetime.fromisoformat(stamp).replace(tzinfo=KST)


@pytest.fixture
def desk(signed_in, fake, monkeypatch, tmp_path):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    assert signed_in.post("/api/accounts", json=KIS).status_code == 201
    path = tmp_path / "holdout.json"
    path.write_text(json.dumps({"holdout": ["000660"]}))
    monkeypatch.setattr(market, "HOLDOUT_FILE", path)
    monkeypatch.setattr(market, "now", lambda: clock("2026-12-21T20:10"))
    fake.intervals = []
    fake.waits = []
    fake.requests = []
    monkeypatch.setattr(pacing, "wait_turn", lambda scope, interval, recheck=None: fake.intervals.append(interval))
    monkeypatch.setattr(market, "time", SimpleNamespace(sleep=fake.waits.append))
    with session_factory()() as db:
        db.add_all([Stock(symbol="005930", name="삼성전자"), Stock(symbol="000660", name="검증용")])
        db.commit()
        yield db


def chart(*dates, more=False):
    rows = [{"dt": day.isoformat().replace("-", ""), "open_pric": "-69,800", "high_pric": "+70500",
             "low_pric": "69600", "cur_prc": "70100", "trde_qty": "9263135", "trde_prica": "648525"} for day in dates]
    return httpx.Response(200, json={"return_code": 0, "stk_dt_pole_chart_qry": rows},
                          headers={"cont-yn": "Y", "next-key": "older"} if more else {})


def test_adjusted_pages_resume_and_daily(desk, fake, monkeypatch, capsys):
    def respond(request):
        assert request.url.path == "/api/dostk/chart"
        assert request.headers["api-id"] == "ka10081"
        fake.requests.append(json.loads(request.content))
        if len(fake.requests) == 1:
            return chart(LAST, more=True)
        if len(fake.requests) == 2:
            assert request.headers["cont-yn"] == "Y" and request.headers["next-key"] == "older"
            return chart(LAST, FIRST, more=True)
        return chart(LAST + timedelta(days=1), LAST, more=True)

    monkeypatch.setattr(fake, "kiwoom", respond)
    result = market.collect(desk, first=FIRST, interval=0.8)
    assert result.total == result.processed == 1
    assert result.calls == result.rows == 2
    assert fake.intervals == [0.8, 0.8] and Kiwoom.PAUSE == 0
    assert fake.requests == [{"stk_cd": "005930", "base_dt": "20261221", "upd_stkpc_tp": "1"}] * 2
    row = desk.get(MarketDailyBar, ("005930", LAST))
    assert (row.open_krw, row.high_krw, row.low_krw, row.close_krw) == (69800, 70500, 69600, 70100)
    assert (row.volume, row.turnover_krw) == (9263135, 648_525_000_000)
    assert row.adjusted and row.read_at.tzinfo
    assert desk.scalar(select(DailyBar)) is None
    assert market.collect(desk, first=FIRST).skipped == 1
    assert market.collect(desk).calls == 0
    monkeypatch.setattr(market, "now", lambda: clock("2026-12-22T22:00"))
    assert market.collect(desk).rows == 1
    assert len(fake.requests) == 3 and fake.requests[-1]["base_dt"] == "20261222"
    assert len(desk.scalars(select(MarketDailyBar)).all()) == 3
    output = capsys.readouterr().out
    assert "예상 호출 1" in output and "예상 시간" in output and "남음 0 호출 2" in output


def test_missing_middle_holiday_and_nontrading(desk, fake, monkeypatch):
    start = date(2026, 12, 16)
    desk.add(MarketDay(day=date(2026, 12, 17), is_open=False))
    desk.add_all([Stock(symbol="000001", name="정지", is_trading=False, trading_status="halted"),
                  Stock(symbol="000002", name="폐지", is_trading=False, trading_status="delisted"),
                  Stock(symbol="500001", name="ETN"), Stock(symbol="069500", name="ETF")])
    desk.commit()

    def respond(request):
        symbol = json.loads(request.content)["stk_cd"]
        fake.requests.append(symbol)
        return chart(LAST, FIRST, start)

    monkeypatch.setattr(fake, "kiwoom", respond)
    assert market.collect(desk, first=start).rows == 15
    assert fake.requests == ["005930", "069500", "500001", "000001", "000002"]
    desk.delete(desk.get(MarketDailyBar, ("500001", FIRST)))
    desk.commit()
    result = market.collect(desk, first=start)
    assert result.skipped == 4 and result.calls == 1 and fake.requests[-1] == "500001"
    assert market.collect(desk, first=start).calls == 0


@pytest.mark.parametrize("stamp,daily", [
    ("2026-12-21T07:50", False), ("2026-12-21T20:09", False),
    ("2026-12-21T05:00", True), ("2026-12-20T15:00", True),
])
def test_refuse_before_accessing_accounts(stamp, daily, monkeypatch):
    monkeypatch.setattr(market, "now", lambda: clock(stamp))
    with pytest.raises(market.OutsideWindow):
        market.collect(None, first=None if daily else FIRST)
    if not daily:
        with pytest.raises(market.OutsideWindow):
            market.collect_investors(None, days=7)


def test_retry_and_window_recheck_before_next_page(desk, fake, monkeypatch):
    monkeypatch.setattr(market, "now", lambda: clock("2026-12-22T07:49"))

    def respond(request):
        fake.requests.append(json.loads(request.content)["base_dt"])
        if len(fake.requests) == 1:
            return httpx.Response(429)
        if len(fake.requests) == 2:
            raise httpx.ReadTimeout("timeout")
        monkeypatch.setattr(market, "now", lambda: clock("2026-12-22T07:50"))
        return chart(LAST, more=True)

    monkeypatch.setattr(fake, "kiwoom", respond)
    result = market.collect(desk, first=FIRST)
    assert result.stopped and result.calls == 3 and not result.failed
    assert fake.requests == ["20261221"] * 3 and fake.waits == [2, 5]
    assert desk.scalar(select(MarketDailyBar)) is None


def test_abort_after_twenty_consecutive_failures(desk, fake, monkeypatch, capsys):
    desk.add_all(Stock(symbol=f"{n:06d}", name=str(n)) for n in range(1, 22))
    desk.commit()
    monkeypatch.setattr(fake, "kiwoom", lambda request: httpx.Response(200, json={
        "return_code": 1, "return_msg": "private broker detail"}))
    result = market.collect(desk, first=LAST)
    assert len(result.failed) == result.processed == 20
    assert result.stopped and result.calls == 60 and result.total == 22
    output = capsys.readouterr().out
    assert "실패 000020" in output and "남음 2" in output and "private broker detail" not in output


def test_no_holdout_or_unsafe_interval_blocks_collection(desk, fake):
    for interval in (0, 0.49, float("nan")):
        with pytest.raises(market.CollectionError):
            market.collect(desk, first=LAST, interval=interval)
    market.HOLDOUT_FILE.write_text("{}")
    with pytest.raises(market.CollectionError):
        market.collect_investors(desk, days=5)
    assert not fake.intervals


def test_investors_unwatched_paging_and_resume(desk, fake, monkeypatch):
    def respond(request):
        assert request.headers["tr_id"] == "FHPTJ04160001"
        assert request.url.params["FID_INPUT_ISCD"] == "005930"
        until = request.url.params["FID_INPUT_DATE_1"]
        fake.requests.append(until)
        if len(fake.requests) == 2:
            return httpx.Response(429)
        stamps = ["20261221"] if until == "20261221" else ["20261218", "20261217"]
        return httpx.Response(200, json={"rt_cd": "0", "output2": [
            {"stck_bsop_date": stamp, "stck_clpr": "70000", "frgn_ntby_qty": "-20", "orgn_ntby_qty": "10",
             "frgn_ntby_tr_pbmn": "-2", "orgn_ntby_tr_pbmn": "1"} for stamp in stamps]})

    monkeypatch.setattr(fake, "kis", respond)
    result = market.collect_investors(desk, days=3)
    assert result.calls == 3 and result.rows == 2
    assert fake.requests == ["20261221", "20261220", "20261220"] and fake.waits == [2]
    assert fake.intervals == [0.5] * 3 and Kis.QUOTE_PAUSE != 0.5
    row = desk.get(InvestorDaily, (LAST, "005930"))
    assert (row.foreign_qty, row.institution_qty, row.foreign_mkrw, row.institution_mkrw) == (-20, 10, -2, 1)
    assert market.collect_investors(desk, days=3).calls == 0
    assert desk.get(InvestorDaily, (date(2026, 12, 17), "005930")) is None

    # The watch collector has since added other corporations. Fill only the gap after Friday.
    prior = desk.get(InvestorDaily, (FIRST, "005930"))
    prior.etc_corp_mkrw = 42
    prior.foreign_qty = -10
    desk.delete(row)
    desk.commit()
    assert market.collect_investors(desk, days=3).rows == 1
    desk.refresh(prior)
    assert (prior.etc_corp_mkrw, prior.foreign_qty) == (42, -10)


def test_a_stock_the_broker_has_no_bars_for_is_empty_and_not_a_failure(desk, fake, monkeypatch):
    nothing = {"dt": "", "open_pric": "", "high_pric": "", "low_pric": "", "cur_prc": "", "trde_qty": "", "trde_prica": ""}
    monkeypatch.setattr(fake, "kiwoom", lambda request: httpx.Response(200, json={"return_code": 0, "stk_dt_pole_chart_qry": [nothing]}))
    result = market.collect(desk)
    assert result.empty == 1 and result.rows == 0 and not result.failed and not result.stopped


def test_stocks_that_left_the_exchange_are_read_back_a_page_at_a_time(desk, fake, monkeypatch):
    # 000360 is only in DART's list, 005930 is still listed, 000660 is held out.
    desk.add_all([DartCorp(symbol=s, corp_code="0" * 7 + str(n), corp_name=s) for n, s in enumerate(("000360", "005930", "000660"))])
    desk.commit()
    pages = {"20261221": [("20150414", 1100), ("20150413", 1350)], "20150412": []}

    def respond(request):
        query = request.url.params
        fake.requests.append((query["FID_INPUT_ISCD"], query["FID_INPUT_DATE_2"]))
        assert request.headers["tr_id"] == "FHKST03010100" and query["FID_INPUT_DATE_1"] == "20150102"
        return httpx.Response(200, json={"rt_cd": "0", "output2": [
            {"stck_bsop_date": d, "stck_oprc": "1100", "stck_hgpr": "1205", "stck_lwpr": "975", "stck_clpr": str(c), "acml_vol": "1099733",
             "acml_tr_pbmn": "1171114390"} for d, c in pages[query["FID_INPUT_DATE_2"]]] or [{}]})

    monkeypatch.setattr(fake, "kis", respond)
    result = market.collect_delisted(desk, date(2015, 1, 2), interval=0.2)
    assert fake.requests == [("000360", "20261221"), ("000360", "20150412")]
    assert result.rows == 2 and not result.failed and not result.stopped
    row = desk.get(MarketDailyBar, ("000360", date(2015, 4, 14)))
    assert row.close_krw == 1100 and row.turnover_krw == 1_171_114_390 and row.adjusted
    assert market.collect_delisted(desk, date(2015, 1, 2)).skipped == 1 and len(fake.requests) == 2
    with pytest.raises(market.CollectionError):
        market.collect(desk, first=date(2015, 1, 2), interval=0.2)  # Kiwoom keeps its slower pace


def test_bad_symbol_does_not_undo_completed_symbols(desk, fake, monkeypatch):
    desk.add(Stock(symbol="000001", name="첫 종목"))
    desk.commit()

    def respond(request):
        symbol = json.loads(request.content)["stk_cd"]
        fake.requests.append(symbol)
        if len(fake.requests) == 1:
            return httpx.Response(200, json={"stk_dt_pole_chart_qry": [{"dt": "20261221"}]})
        return chart(LAST)

    monkeypatch.setattr(fake, "kiwoom", respond)
    first = market.collect(desk)
    assert first.failed == ["000001"] and first.rows == 1 and not first.stopped
    assert market.collect(desk).skipped == 1
    assert fake.requests == ["000001", "005930", "000001"]
