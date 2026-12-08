"""The stock report: its numbers from what is stored, the rule's text, what a chosen AI may add, and the judging of its conditions."""
import json
import subprocess
from datetime import date, timedelta

from sqlalchemy import select

from app import agents
from app.auth import now
from app.brokers.base import KST
from app.db import session_factory
from app.models import DailyBar, InvestorDaily, MarketQuote, Report, ReportCheck, ThemeStock, User
from app.reports import checks, service, stock

from .test_causes import stamp, tavily  # noqa: F401  the fixture
from .test_reports import connect, seed_portfolio
from .test_services import GOOD


def index_days(fake, days) -> None:
    """A KOSPI that rises half a percent every other day and falls a quarter on the others."""
    level, market = 5000.0, []
    for n, day in enumerate(days):
        level *= 1 + (0.005 if n % 2 else -0.0025)
        market.append((day.strftime("%Y%m%d"), round(level, 2)))
    fake.market = {"0001": market}


def ask(signed_in, symbol="AAA") -> dict:
    return signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "stock", "symbol": symbol}).json()["report_id"]).json()


def test_a_stock_report_is_computed_from_stored_bars_and_written_by_rule(signed_in, fake, monkeypatch):
    account = connect(signed_in)
    days = seed_portfolio(account)
    index_days(fake, days)
    with session_factory()() as db:
        closes = [float(c) for c in db.scalars(select(DailyBar.close_krw).where(DailyBar.symbol == "AAA").order_by(DailyBar.trade_date))]
        for n, day in enumerate(days[-3:]):
            db.add(InvestorDaily(trade_date=day, symbol="AAA", close_krw=1, foreign_qty=100 * (n + 1), institution_qty=-50, foreign_mkrw=8, institution_mkrw=-4))
        db.add(ThemeStock(theme_code="T1", symbol="AAA", theme_name="반도체_생산", name="가나전자", seen_on=days[-1]))
        db.commit()
    monkeypatch.setattr(service, "start", service.execute)
    assert signed_in.post("/api/reports", json={"kind": "stock"}).json()["code"] == "symbol_required"
    assert signed_in.post("/api/reports", json={"kind": "stock", "symbol": "ZZZ"}).json()["code"] == "unknown_symbol"
    asked = signed_in.post("/api/reports", json={"kind": "stock", "symbol": "AAA"})
    assert asked.status_code == 202 and asked.json()["symbol"] == "AAA" and asked.json()["status"] == "writing"
    report = signed_in.get(f"/api/reports/{asked.json()['report_id']}").json()
    assert report["status"] == "done" and report["writer"] == "rule" and report["error"] is None
    f, body = report["facts"], report["body"]
    assert set(f) == {"as_of", "stock", "price", "market", "supply", "themes", "disclosures", "held", "holding", "trades", "checks", "technical", "intraday", "day_supply", "peers", "strategy", "past", "finance"}
    price = f["price"]
    assert price["as_of"] == days[-1].isoformat() and price["bars"] == 70 and price["close_krw"] == closes[-1]
    assert price["returns_pct"]["d20"] == round((closes[-1] / closes[-21] - 1) * 100, 2) and price["returns_pct"]["d120"] is None
    ma20 = sum(closes[-20:]) / 20
    assert price["averages"]["ma20"] == {"value_krw": round(ma20), "above": closes[-1] > ma20, "gap_pct": round((closes[-1] / ma20 - 1) * 100, 2)} and price["averages"]["ma120"] is None
    assert price["range_52w"]["complete"] is False and abs(price["range_52w"]["high_krw"] - max(closes) * 1.01) < 0.01 and 0 <= price["range_52w"]["position_pct"] <= 100
    assert price["turnover"]["ratio"] == round(closes[-1] / (sum(closes[-21:-1]) / 20), 2) and price["volatility"]["daily_pct"] > 0 and price["volatility"]["atr_pct"] > 0
    assert len(price["series"]) == 60 and price["series"][-1]["ma20"] == round(ma20) and price["series"][-1]["ma60"] is not None
    market = f["market"]
    assert market["name"] == "코스피" and market["excess_pct"]["d20"] == round(price["returns_pct"]["d20"] - market["index_returns_pct"]["d20"], 2) and market["series"][0] == {"date": days[-60].isoformat(), "stock": 100.0, "index": 100.0}
    assert f["supply"]["foreign"] == {"d5_qty": 600, "d20_qty": 600, "d5_mkrw": 24, "d20_mkrw": 24, "streak_days": 3} and f["supply"]["institution"]["streak_days"] == -3 and len(f["supply"]["rows"]) == 3
    assert [(t["theme_code"], t["name"], t["change_pct"]) for t in f["themes"]["rows"]] == [("T1", "반도체 생산", None)]
    # Five shares bought at 80,000 in a million won of assets.
    assert f["held"] is True and f["holding"] == {"qty": 5, "avg_price_krw": 80_000.0, "price_krw": 80_000.0, "value_krw": 400_000.0, "pnl_krw": 30_000.0, "return_pct": 0.0, "weight_pct": 40.0}
    assert f["disclosures"] is None and f["trades"] is None
    assert report["warnings"] == ["disclosures", "minutes", "finance", "news"]
    # The rule's text and its three conditions.
    assert asked.json()["title"] == report["title"] == f"가나전자 {date.fromisoformat(report['period_end']):%y.%m.%d} 종목분석"
    assert body["conclusion"].startswith("가나전자는 ")
    lines = body["lines"]
    assert set(lines) == {"trend", "rsi", "macd", "intraday", "finance", "peers", "supply", "day_supply", "disclosures", "news", "strategy", "holding"} and all(len(x) <= 3 for x in lines.values())
    assert lines["supply"] == ["외국인은 3일 동안 600주를 순매수했다.", "기관은 3일 동안 150주를 순매도했다."]
    assert lines["holding"] == ["5주를 보유 중이고 평균 매입가 80,000원 대비 +0.0%다.", "평가자산의 40.0%다."]
    assert lines["disclosures"] == lines["finance"] == lines["intraday"] == lines["strategy"] == lines["peers"] == []
    # Seventy bars are too few for the 120-day average and the cloud, and the report says so.
    assert f["technical"]["order"] is None and f["technical"]["cloud"] is None and f["technical"]["rsi"] and f["technical"]["macd"]
    assert "일봉이 모자라 계산하지 못한 지표가 있다: 이동평균 배열, 구름대." in body["limits"] and len(body["limits"]) == 5
    assert "외국인 3일 연속 순매수" in body["signals"]["for"] and "기관 3일 연속 순매도" in body["signals"]["against"]
    assert f["past"] is None and f["peers"] is None and f["strategy"] is None and f["intraday"] is None and f["finance"] is None
    made = report["checks"]
    assert [(c["key"], c["kind"], c["horizon_days"], c["status"]) for c in made] == [("ma20_5d", "above_ma", 5, "pending"), ("close_20d", "close_above", 20, "pending"), ("kospi_20d", "beats_index", 20, "pending")]
    assert made[1]["threshold_krw"] == closes[-1] and made[1]["label"] == f"20거래일 뒤의 종가가 기준일 종가 {closes[-1]:,.0f}원보다 높다" and made[0]["due_on"] == stock.weekdays_after(days[-1], 5).isoformat()
    assert [c["key"] for c in body["checks"]] == ["ma20_5d", "close_20d", "kospi_20d"] and report["checks_summary"]["pending"] == 3
    # The same stock on the same day rewrites the same report and its conditions.
    again = ask(signed_in)
    assert again["report_id"] == report["report_id"] and len(again["checks"]) == 3
    listed = signed_in.get("/api/reports", params={"kind": "stock"}).json()["reports"]
    assert [(r["symbol"], r["checks_summary"]["total"], r["checks_summary"]["hit_rate_pct"]) for r in listed] == [("AAA", 3, None)]
    found = signed_in.get("/api/report-checks", params={"symbol": "AAA"}).json()
    assert found["summary"] == {"total": 3, "met": 0, "missed": 0, "pending": 3, "void": 0, "hit_rate_pct": None} and len(found["checks"]) == 3
    assert signed_in.get("/api/report-checks", params={"status": "met"}).json()["checks"] == []
    # Deleting the report takes its conditions with it.
    assert signed_in.delete(f"/api/reports/{report['report_id']}").status_code == 204
    assert signed_in.get("/api/report-checks").json()["summary"]["total"] == 0


def test_a_stock_without_bars_still_makes_a_report(signed_in, fake, monkeypatch):
    seed_portfolio(connect(signed_in))
    with session_factory()() as db:
        db.query(DailyBar).filter(DailyBar.symbol == "CCC").delete()
        db.commit()
    monkeypatch.setattr(service, "start", service.execute)
    report = ask(signed_in, "CCC")
    assert report["status"] == "done" and report["facts"]["price"] is None and report["checks"] == [] and report["checks_summary"] is None
    assert report["warnings"] == ["bars", "kospi", "supply", "themes", "disclosures", "minutes", "finance", "news"]
    assert report["title"] == f"마바제약 {date.fromisoformat(report['period_end']):%y.%m.%d} 종목분석"


def test_due_conditions_are_judged_from_the_daily_bars(signed_in, fake):
    days = seed_portfolio(connect(signed_in))
    made_on = days[-26]
    with session_factory()() as db:
        user = db.scalar(select(User))
        for n, day in enumerate(days):
            db.add(MarketQuote(series="kospi", trade_date=day, close=5000 + n))
        db.commit()
        found = stock.facts(db, user, "AAA", made_on)
        assert found["price"]["as_of"] == made_on and [c["key"] for c in found["checks"]] == ["ma20_5d", "close_20d", "kospi_20d"]
        report = Report(user_id=user.user_id, kind="stock", symbol="AAA", period_start=made_on, period_end=made_on, status="done")
        db.add(report)
        db.flush()
        checks.store(db, report, found["checks"], {})
        db.commit()
        closes = {d: float(c) for d, c in db.execute(select(DailyBar.trade_date, DailyBar.close_krw).where(DailyBar.symbol == "AAA"))}
        # Before the fifth bar nothing is judged.
        assert checks.judge_due(db, days[-23]) == {}
        # On the day the five day check is due its bar is there: it is judged, the others wait.
        fifth, twentieth = days[-21], days[-6]
        checks.judge_due(db, fifth + timedelta(days=3))
        by = {c.key: c for c in db.scalars(select(ReportCheck))}
        ma20 = sum(closes[d] for d in days[-40:-20]) / 20
        assert by["ma20_5d"].status == ("met" if closes[fifth] > ma20 else "missed") and by["ma20_5d"].judged_on == fifth and round(float(by["ma20_5d"].observed_value), 2) == round(ma20, 2)
        assert by["close_20d"].status == "pending" and by["kospi_20d"].status == "pending"
        checks.judge_due(db, days[-1])
        db.expire_all()
        by = {c.key: c for c in db.scalars(select(ReportCheck))}
        assert by["close_20d"].status == ("met" if closes[twentieth] > closes[made_on] else "missed") and by["close_20d"].judged_on == twentieth and float(by["close_20d"].observed_close_krw) == closes[twentieth]
        index = (5000 + days.index(twentieth)) / (5000 + days.index(made_on)) - 1
        assert by["kospi_20d"].status == ("met" if closes[twentieth] / closes[made_on] - 1 > round(index * 100, 2) / 100 else "missed") and float(by["kospi_20d"].observed_value) == round(index * 100, 2)
        # A stock whose bars never came is given up two weeks after the day, and is not counted right or wrong.
        gone = Report(user_id=user.user_id, kind="stock", symbol="GONE", period_start=made_on, period_end=made_on, status="done")
        db.add(gone)
        db.flush()
        checks.store(db, gone, [{**found["checks"][1], "key": "close_20d"}], {})
        db.commit()
        assert checks.judge_due(db, days[-1]) == {} and checks.judge_due(db, found["checks"][1]["due_on"] + timedelta(days=15)) == {"void": 1}
    listed = signed_in.get("/api/report-checks").json()
    judged = listed["summary"]["met"] + listed["summary"]["missed"]
    assert listed["summary"]["total"] == 4 and judged == 3 and listed["summary"]["void"] == 1 and listed["summary"]["hit_rate_pct"] == round(listed["summary"]["met"] / 3 * 100, 1)
    assert [c["symbol"] for c in signed_in.get("/api/report-checks", params={"status": "void"}).json()["checks"]] == ["GONE"]
    detail = signed_in.get(f"/api/reports/{listed['checks'][-1]['report_id']}").json()
    assert detail["checks_summary"]["total"] in (1, 3)


def test_a_chosen_ai_writes_the_conclusion_and_explains_the_conditions_but_not_with_its_own_numbers_or_advice(signed_in, fake, tavily, monkeypatch):  # noqa: F811
    days = seed_portfolio(connect(signed_in))
    index_days(fake, days)
    tavily["results"] = {"가나전자": [("가나전자 3분기 영업이익 12조", "https://news.example.com/n1", stamp(days[-2]), 0.9, "영업이익이 12조 원을 넘었다"), ("가나전자 신제품 공개", "https://news.example.com/n2", stamp(days[-3]), 0.8, "신제품을 공개했다")]}
    assert signed_in.put("/api/settings/service-keys/tavily", json={"api_key": GOOD}).status_code == 200
    sent = []

    def run(args, prompt, cwd):
        sent.append(prompt)
        text = "ok" if "ok 라고만" in prompt else json.dumps({
            "conclusion": "가나전자는 20거래일 동안의 흐름을 20일선과 함께 확인했다",
            "checks": {"ma20_5d": "20일선은 최근 한 달의 평균 가격이라 추세가 이어지는지 본다", "close_20d": "777원을 넘는지 본다", "kospi_20d": "지금 매수하기 좋은 자리다", "made_up": "없는 조건"},
            "news": {"lines": ["3분기 영업이익이 12조 원을 넘었다고 보도됐다"], "refs": [1]}}, ensure_ascii=False)
        return subprocess.CompletedProcess(args, 0, json.dumps({"is_error": False, "result": text, "usage": {"input_tokens": 1200, "output_tokens": 150}, "modelUsage": {"claude-sonnet-5-5": {}}}), "")

    monkeypatch.setattr(agents, "run", run)
    monkeypatch.setattr(agents, "path_of", lambda key: "/usr/bin/claude")
    monkeypatch.setattr(service, "start", service.execute)
    signed_in.post("/api/settings/service-keys/claude_code/checks")
    signed_in.put("/api/settings/ai", json={"provider": "claude_code", "model": "sonnet"})
    report = ask(signed_in)
    body = report["body"]
    assert (report["writer"], report["ai_model"]) == ("claude_code", "claude-sonnet-5-5")
    assert body["conclusion"] == "가나전자는 20거래일 동안의 흐름을 20일선과 함께 확인했다."
    # The sentence with a number of its own and the one that advises are gone.
    assert [(c["key"], c["note"]) for c in report["checks"]] == [("ma20_5d", "20일선은 최근 한 달의 평균 가격이라 추세가 이어지는지 본다."), ("close_20d", None), ("kospi_20d", None)]
    assert body["lines"]["news"] == ["3분기 영업이익이 12조 원을 넘었다고 보도됐다."]
    assert [w for w in report["warnings"] if w.startswith("ai")] == ["ai_number:check:close_20d", "ai_advice:check:kospi_20d"]
    assert [(s["kind"], s["url"], s["used"]) for s in report["sources"]] == [("news", "https://news.example.com/n1", True), ("news", "https://news.example.com/n2", False)]
    assert tavily["asked"][-1]["query"] == "가나전자 AAA 실적 공시 수주 이슈"
    # The model got prices and returns. It did not get how much is held, what it cost or what it is worth.
    prompt = sent[-1]
    assert '"close_krw"' in prompt and '"held": true' in prompt and "가나전자" in prompt
    assert [word for word in ("qty\": 5", "avg_price_krw", "pnl_krw", "weight_pct", "400000", "account") if word in prompt] == []
    # An agent that fails leaves the rule's report and says so.
    monkeypatch.setattr(agents, "run", lambda args, prompt, cwd: subprocess.CompletedProcess(args, 1, "not json", "boom"))
    again = ask(signed_in)
    assert again["writer"] == "rule" and again["body"]["conclusion"].startswith("가나전자는 ") and "추세" in again["body"]["conclusion"] and "ai:agent_failed" in again["warnings"]
