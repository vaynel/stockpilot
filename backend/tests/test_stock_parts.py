"""The parts of the stock report: the indicators, the company's statement, what a filing says, the theme, the strategy and the sentences."""
import io
import zipfile
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
import talib

from app import external
from app.auth import now
from app.brokers.base import KST
from app.db import session_factory
from app.market import bars as minutes
from app.market import disclosures
from app.models import DailyBar, DartCorp, Disclosure, IntradayEstimate, Report, ReportCheck, Strategy, StrategyAssignment, StrategyVersion, ThemeStock, User
from app.reports import filings, finance, service, stock, technical

from .test_reports import connect, seed_portfolio
from .test_services import GOOD
from .test_stock_report import ask, index_days


def rising(count: int, step: float = 1.004) -> list:
    """Daily bars that rise a little every day, with a small dip every fifth day so that RSI has both sides."""
    day, close, found = date(2026, 1, 1), 10_000.0, []
    for n in range(count):
        close *= step if n % 5 else 0.998
        found.append(SimpleNamespace(trade_date=day + timedelta(days=n), open_krw=close, high_krw=close * 1.01, low_krw=close * 0.99, close_krw=close, volume=1000, turnover_krw=close * 1000))
    return found


def test_indicators_come_from_the_bars_and_are_none_when_the_bars_are_too_few():
    bars = rising(200)
    price = stock.price_of(bars)
    found = technical.of(bars, price)
    close = np.array([b.close_krw for b in bars])
    high, low = np.array([b.high_krw for b in bars]), np.array([b.low_krw for b in bars])
    assert found["order"] == "rising"
    assert found["rsi"]["value"] == round(float(talib.RSI(close, 14)[-1]), 1) and found["rsi"]["zone"] == "high" and len(found["rsi"]["series"]) == 60
    line, signal, hist = talib.MACD(close, 12, 26, 9)
    assert found["macd"]["value_krw"] == round(float(line[-1])) and found["macd"]["above"] == bool(hist[-1] > 0)
    # The cloud of the last day is made from the range of the days up to 26 bars before it.
    at = len(bars) - 1 - 26
    middle = lambda n, i: (high[i - n + 1: i + 1].max() + low[i - n + 1: i + 1].min()) / 2  # noqa: E731
    one, two = (middle(9, at) + middle(26, at)) / 2, middle(52, at)
    cloud = found["cloud"]
    assert (cloud["top_krw"], cloud["bottom_krw"]) == (round(max(one, two)), round(min(one, two))) and cloud["position"] == "above" and cloud["ahead"] == "rising"
    # Sixty days and the 26 ahead of them, which have no date yet.
    assert len(cloud["series"]) == 86 and [p["date"] for p in cloud["series"][-26:]] == [None] * 26 and cloud["series"][59]["date"] == bars[-1].trade_date
    last = len(bars) - 1
    assert cloud["series"][-1]["lead2_krw"] == round(middle(52, last))
    below = found["levels"]["below"]
    assert below["price_krw"] < price["close_krw"] and below["gap_pct"] < 0
    assert technical.of(bars[-60:], stock.price_of(bars[-60:]))["cloud"] is None
    few = technical.of(bars[-10:], stock.price_of(bars[-10:]))
    assert few["rsi"] is None and few["macd"] is None and few["order"] is None
    assert technical.of(bars[:1], stock.price_of(bars[:1])) is None


def test_a_price_that_never_moves_does_not_break_the_indicators():
    flat = [SimpleNamespace(trade_date=date(2026, 1, 1) + timedelta(days=n), open_krw=100, high_krw=100, low_krw=100, close_krw=100, volume=0, turnover_krw=0) for n in range(150)]
    found = technical.of(flat, stock.price_of(flat))
    assert found["order"] == "mixed" and found["cloud"]["position"] == "inside" and found["levels"] == {"above": None, "below": None}
    assert all(isinstance(line, str) for line in stock.trend_lines({"price": stock.price_of(flat), "technical": found}))


def account(sj, account_id, name, now_, before, older):
    return {"sj_div": sj, "account_id": account_id, "account_nm": name, "thstrm_amount": now_, "frmtrm_amount": before, "bfefrmtrm_amount": older, "rcept_no": "20260301000001"}


STATEMENT = [account("BS", "ifrs-full_Equity", "자본총계", "3000", "2500", "2000"), account("BS", "ifrs-full_EquityAttributableToOwnersOfParent", "지배기업 소유주지분", "2,000", "1800", "1700"),
             account("BS", "ifrs-full_Liabilities", "부채총계", "1500", "1400", "1300"), account("CIS", "ifrs-full_Revenue", "영업수익", "1084", "1000", "900"),
             account("CIS", "-표준계정코드 미사용-", "영업 이익", "90", "80", "-5"), account("CIS", "ifrs-full_ProfitLoss", "당기순이익", "300", "-10", "20"),
             account("CIS", "ifrs-full_ProfitLossAttributableToOwnersOfParent", "지배기업 소유주지분", "250", "-12", "18")]


@pytest.fixture
def dart():
    """A DART with one company's statement, one supply contract and one rights issue."""
    state = {"statement": {("2025", "CFS"): STATEMENT}, "status": None, "calls": [], "document": "1. 계약내역 계약금액(원) 41,200,000,000 최근매출액(원) 4,120,000,000,000 매출액대비(%) 1.0 대규모법인여부"}

    def answer(request: httpx.Request) -> httpx.Response:
        path, asked = request.url.path.rsplit("/", 1)[-1], request.url.params
        state["calls"].append(path)
        if path == "fnlttSinglAcntAll.json":
            rows = state["statement"].get((asked["bsns_year"], asked["fs_div"]))
            return httpx.Response(200, json={"status": state["status"] or ("000" if rows else "013"), "list": rows or []})
        if path == "document.xml":
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w") as archive:
                archive.writestr("a.xml", f"<DOCUMENT><P>{state['document']}</P></DOCUMENT>")
            return httpx.Response(200, content=packed.getvalue())
        if path == "piicDecsn.json":
            return httpx.Response(200, json={"status": "000", "list": [{"rcept_no": "R1", "nstk_ostk_cnt": "1,000", "bfic_tisstk_ostk": "8,000"}]})
        return httpx.Response(200, json={"status": "013"})

    external.transport = httpx.MockTransport(answer)
    yield state
    external.transport = None


def test_the_statement_is_the_owners_part_and_a_base_at_or_below_zero_gives_no_ratio(dart):
    found = finance.statement("k", "c", date(2026, 12, 2))
    assert (found["year"], found["basis"], found["rcept_no"]) == (2025, "연결", "20260301000001")
    assert [y["revenue_krw"] for y in found["years"]] == [900, 1000, 1084] and [y["net_krw"] for y in found["years"]] == [18, -12, 250]
    assert (found["revenue_growth_pct"], found["operating_growth_pct"], found["margin_pct"], found["margin_before_pct"]) == (8.4, 12.5, 8.3, 8.0)
    assert (found["roe_pct"], found["debt_ratio_pct"]) == (12.5, 50.0)
    assert finance.value_of(found, 100, 50.0) == {"market_cap_krw": 5000.0, "per": 20.0, "pbr": 2.5}
    assert finance.value_of({**found, "years": [{"net_krw": -1}]}, 100, 50.0)["per"] is None and finance.value_of(found, None, 50.0) is None
    assert finance.growth(5, -3) is None and finance.growth(-5, 10) == -150.0 and finance.ratio(1, 0) is None
    # Last year's report is not filed yet, and the company has no subsidiary: the one before, on its own.
    dart["statement"] = {("2024", "OFS"): STATEMENT}
    assert (lambda s: (s["year"], s["basis"]))(finance.statement("k", "c", date(2026, 2, 1))) == (2024, "별도")
    dart["statement"] = {}
    assert finance.statement("k", "c", date(2026, 12, 2)) is None
    dart["status"] = "020"
    with pytest.raises(disclosures.DartError):
        finance.statement("k", "c", date(2026, 12, 2))


def test_the_sentences_of_a_loss_do_not_call_it_a_profit():
    fin = {"year": 2025, "revenue_growth_pct": None, "operating_growth_pct": None, "margin_pct": None, "roe_pct": -4.0, "debt_ratio_pct": None, "years": [{"operating_krw": -773_000_000_000}], "value": None}
    assert stock.finance_lines(fin) == ["2025년 영업손실은 7,730억 원이다.", "ROE -4.0%다."]
    fin = {"year": 2025, "revenue_growth_pct": 8.4, "operating_growth_pct": -17.1, "margin_pct": 9.1, "roe_pct": 12.6, "debt_ratio_pct": 64.0, "years": [{"operating_krw": 1}],
           "value": {"market_cap_krw": 3.9e12, "per": 13.5, "pbr": 1.7}}
    assert stock.finance_lines(fin) == ["2025년 매출은 8.4% 늘었고 영업이익은 17.1% 줄었다.", "영업이익률 9.1%, ROE 12.6%, 부채비율 64.0%다.", "시가총액은 3.90조 원이고 지난 순이익의 13.5배(PER), 자본의 1.7배(PBR)다."]


def test_a_contract_and_a_rights_issue_are_read_and_the_other_filings_keep_their_title(dart):
    day = date(2026, 11, 27)
    rows = [{"rcept_no": n, "report_nm": name, "date": day} for n, name in (("C1", "단일판매ㆍ공급계약체결"), ("C2", "단일판매ㆍ공급계약해지"), ("R1", "주요사항보고서(유상증자결정)"), ("Q1", "분기보고서"))]
    filings.read("k", "corp", rows)
    assert [r["detail"] for r in rows] == [{"kind": "contract", "amount_krw": 41_200_000_000, "of_sales_pct": 1.0}, None, {"kind": "rights_issue", "new_shares": 1000, "of_shares_pct": 12.5}, None]
    assert stock.filing_lines({"days": 30, "risk": [], "rows": rows}) == ["최근 30일에 위험 공시는 없다.", "11월 27일 공급계약은 412억 원이다. 최근 매출액의 1.0%다.", "11월 27일 유상증자는 새 주식 1,000주로 늘리기 전의 12.5%다."]
    # An amount that is not there is not guessed. Without a key nothing is opened.
    dart["document"] = "계약금액 해당사항 없음"
    filings.read("k", "corp", rows[:1])
    assert rows[0]["detail"] is None
    before = len(dart["calls"])
    filings.read(None, "corp", rows)
    assert len(dart["calls"]) == before


def test_the_report_reads_the_theme_the_strategy_the_day_and_the_last_reports_conditions(signed_in, fake, dart, monkeypatch):
    owner = connect(signed_in)
    days = seed_portfolio(owner)
    index_days(fake, days)
    today = now().astimezone(KST).date()
    dart["statement"] = {(str(today.year - 1), "CFS"): STATEMENT}
    with session_factory()() as db:
        user = db.query(User).first()
        for symbol, name in (("AAA", "가나전자"), ("BBB", "다라반도체"), ("CCC", "마바제약"), ("NOBARS", "일봉없음")):
            db.add(ThemeStock(theme_code="T1", symbol=symbol, theme_name="반도체_장비", name=name, seen_on=today))
        strategy = Strategy(key="example_high", name="예시 고가 돌파")
        db.add(strategy)
        db.flush()
        version = StrategyVersion(strategy_id=strategy.strategy_id, version_no=1, params={}, status="passed")
        db.add(version)
        db.flush()
        db.add(StrategyAssignment(account_id=owner, version_id=version.version_id, universe="bars_all", budget_krw=100_000, max_positions=1))
        earlier = Report(user_id=user.user_id, kind="stock", symbol="AAA", period_start=days[0], period_end=days[-30], status="done")
        db.add(earlier)
        db.flush()
        for key, status in (("ma20_5d", "met"), ("close_20d", "missed")):
            db.add(ReportCheck(report_id=earlier.report_id, symbol="AAA", key=key, kind="close_above", horizon_days=5, made_on=days[-30], base_close_krw=1, due_on=days[-25], label="x", status=status))
        db.add(DartCorp(symbol="AAA", corp_code="00000001", corp_name="가나전자", checked_at=now()))
        db.add(Disclosure(rcept_no="C1", rcept_dt=today - timedelta(days=3), symbol="AAA", corp_name="가나전자", report_nm="단일판매ㆍ공급계약체결", filer_name="가나전자", is_risk=False))
        # The market's ETF closed at 100 the day before. The day's estimates of who bought the stock.
        db.add(DailyBar(symbol="069500", trade_date=days[-2], open_krw=100, high_krw=100, low_krw=100, close_krw=100, volume=1, turnover_krw=100))
        for at, foreign, institution in (("0930", 1_000, -200), ("1430", 3_000, 500)):
            db.add(IntradayEstimate(trade_date=days[-1], symbol="AAA", at=at, foreign_qty=foreign, institution_qty=institution, read_at=now()))
        db.commit()
    slots = np.full(391, np.nan)
    slots[0], slots[10], slots[390] = 100, 120, 115
    day = minutes.DayBars(days[-1], slots, slots, slots, slots, np.zeros(391))
    monkeypatch.setattr(minutes, "load", lambda symbol, start, end, client=None: [day])
    monkeypatch.setattr(external, "key_of", lambda db, user_id, provider: GOOD if provider == "dart" else None)
    monkeypatch.setattr(service, "read_disclosures", lambda *args: [])
    monkeypatch.setattr(service, "start", service.execute)
    report = ask(signed_in)
    f, lines = report["facts"], report["body"]["lines"]
    assert report["status"] == "done" and report["error"] is None
    assert (f["peers"]["theme"], f["peers"]["count"], f["peers"]["listed"]) == ("반도체 장비", 3, 4) and [r["mine"] for r in f["peers"]["rows"]].count(True) == 1
    assert f["peers"]["rows"] == sorted(f["peers"]["rows"], key=lambda r: -r["return_pct"]) and len(lines["peers"]) == 2
    assert (f["intraday"]["open_krw"], f["intraday"]["high_krw"], f["intraday"]["close_krw"], f["intraday"]["position_pct"]) == (100, 120, 115, 75.0)
    # The ETF beside the stock, each from its own close before. Two of the theme's stocks have bars: too few for a median.
    compare = f["intraday"]["compare"]
    assert compare["market"]["symbol"] == "069500" and compare["theme"] is None and len(compare["series"]) == len(f["intraday"]["series"])
    assert compare["series"][-1]["market"] == 15.0 and [p["theme"] for p in compare["series"]] == [None] * len(compare["series"])
    assert lines["intraday"][-1].startswith("전날 종가보다 ") and lines["intraday"][-1].endswith("(+15.0%)보다 낮다.")
    assert f["day_supply"]["source"] == "kis_estimate" and [p["at"] for p in f["day_supply"]["points"]] == ["0930", "1430"]
    last = days[-1]
    assert lines["day_supply"] == [f"{last.month}월 {last.day}일 장중 마지막 추정(14:30)에서 외국인은 3,000주를 순매수, 기관은 500주를 순매수했다."]
    assert f["past"] == {"report_id": f["past"]["report_id"], "date": days[-30].isoformat(), "met": 1, "missed": 1}
    assert f["strategy"][0]["name"] == "예시 고가 돌파" and set(f["strategy"][0]) == {"name", "version_no", "passed", "line_krw", "gap_pct"} and lines["strategy"][0].startswith("배정한 예시 고가 돌파의 조건을 ")
    # The broker here does not tell the number of shares, so the statement is there and the value is not.
    assert f["finance"]["year"] == today.year - 1 and f["finance"]["value"] is None and "value" in report["warnings"] and "상장 주식 수를 읽지 못해" in " ".join(report["body"]["limits"])
    filed = today - timedelta(days=3)
    assert lines["disclosures"] == ["최근 30일에 위험 공시는 없다.", f"{filed.month}월 {filed.day}일 공급계약은 412억 원이다. 최근 매출액의 1.0%다."]


def test_the_conclusion_says_when_the_signals_disagree():
    bars = rising(200)
    price = stock.price_of(bars)
    tech = technical.of(bars, price)
    f = {"stock": {"name": "가나전자", "trading_status": "normal", "is_managed": False, "caution": "투자경고"}, "price": price, "technical": tech, "supply": None, "finance": None, "disclosures": None}
    signals = stock.signals_of(f)
    assert "이동평균 정배열" in signals["for"] and "구름대 위" in signals["for"] and any(x.startswith("RSI ") and x.endswith("과열") for x in signals["against"])
    assert stock.conclusion_of(f, signals) == "가나전자는 상승 추세지만 단기 과열이라 신호가 엇갈린다."
    assert stock.title_of("가나전자", date(2026, 12, 2)) == "가나전자 26.12.02 종목분석"
    calm = {**f, "technical": {**tech, "rsi": {**tech["rsi"], "zone": "middle"}}}
    assert stock.conclusion_of(calm, {"for": ["x"], "against": []}) == "가나전자는 상승 추세이고 신호가 같은 쪽이다."
    assert stock.conclusion_of({**calm, "technical": {**calm["technical"], "order": "mixed"}}, {"for": ["x"], "against": ["y"]}) == "가나전자는 추세가 뚜렷하지 않고 신호가 엇갈린다."
    assert stock.ADVICE.search(stock.conclusion_of(f, signals)) is None
