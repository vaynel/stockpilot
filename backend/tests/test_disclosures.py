"""Disclosures: DART's company codes, the filings of held and watched stocks, the route that lists them, and the portfolio report that reads them."""
import io
import zipfile
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app import external
from app.auth import now
from app.brokers.base import KST
from app.db import session_factory
from app.market import disclosures
from app.models import DartCorp, Disclosure
from app.reports import service

from .test_reports import connect, seed_portfolio
from .test_services import GOOD


def day(back: int) -> str:
    return (now().astimezone(KST).date() - timedelta(days=back)).strftime("%Y%m%d")


@pytest.fixture
def dart():
    """A DART with a company list and filings by company code. `state["filings"][corp_code]` is rows of (days back, number, report name)."""
    state = {"corps": {"005930": ("00126380", "삼성전자"), "035420": ("00266961", "NAVER"), "000660": ("00164779", "SK하이닉스")}, "filings": {}, "calls": [], "status": None, "down": False, "page": 100}

    def answer(request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        state["calls"].append((request.url.path.rsplit("/", 1)[-1], asked.get("corp_code"), asked.get("page_no")))
        if state["down"]:
            raise httpx.ConnectTimeout("no answer")
        if request.url.path == "/api/corpCode.xml":
            rows = "".join(f"<list><corp_code>{code}</corp_code><corp_name>{name}</corp_name><stock_code>{symbol}</stock_code><modify_date>20260101</modify_date></list>" for symbol, (code, name) in state["corps"].items())
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w") as archive:
                archive.writestr("CORPCODE.xml", f"<result>{rows}<list><corp_code>00999999</corp_code><corp_name>비상장</corp_name><stock_code> </stock_code></list></result>")
            return httpx.Response(200, content=packed.getvalue())
        assert request.url.path == "/api/list.json"
        if "corp_code" not in asked:  # the check of the key
            return httpx.Response(200, json={"status": "013" if asked["crtfc_key"] == GOOD else "010", "message": ""})
        if state["status"]:
            return httpx.Response(200, json={"status": state["status"], "message": ""})
        assert asked["end_de"] == day(0) and asked["bgn_de"] == day(30)
        rows = [{"corp_code": asked["corp_code"], "corp_name": "회사", "stock_code": "", "report_nm": name, "rcept_no": number, "flr_nm": "회사", "rcept_dt": day(back)}
                for back, number, name in state["filings"].get(asked["corp_code"], []) if back <= 30]
        if not rows:
            return httpx.Response(200, json={"status": "013", "message": "조회된 데이타가 없습니다."})
        page, size = int(asked["page_no"]), state["page"]
        return httpx.Response(200, json={"status": "000", "page_no": page, "total_page": -(-len(rows) // size), "total_count": len(rows), "list": rows[(page - 1) * size: page * size]})

    external.transport = httpx.MockTransport(answer)
    yield state
    external.transport = None


def test_the_collector_reads_held_and_watched_stocks_by_company_code_and_marks_risk(signed_in, fake, dart):
    connect(signed_in)  # holds NAVER and 삼성전자
    group = signed_in.post("/api/watch-groups", json={"name": "반도체"}).json()["group_id"]
    with session_factory()() as db:
        from app.models import Stock
        db.merge(Stock(symbol="000660", name="SK하이닉스", market="KOSPI"))
        db.merge(Stock(symbol="069500", name="KODEX 200", market="KOSPI"))
        db.commit()
    assert signed_in.post(f"/api/watch-groups/{group}/items", json={"symbols": ["000660", "069500"]}).status_code in (200, 201)
    dart["filings"] = {"00126380": [(0, "20261201000001", "임원ㆍ주요주주특정증권등소유상황보고서"), (3, "20261128000002", "주요사항보고서(유상증자결정)"), (40, "20261020000009", "분기보고서")],
                       "00164779": [(1, "20261130000003", "횡령ㆍ배임혐의발생"), (2, "20261129000004", "[기재정정]단일판매ㆍ공급계약체결")]}
    with session_factory()() as db:
        # Without a DART key nothing is asked.
        assert disclosures.collect_due(db, now()) is None and dart["calls"] == []
    assert signed_in.put("/api/settings/service-keys/dart", json={"api_key": GOOD}).status_code == 200
    dart["calls"].clear()
    dart["page"] = 1  # two rows of a company come on two pages
    with session_factory()() as db:
        found = disclosures.collect_due(db, now())
        assert (found["listed"], found["read"], found["new"], found["failed"], found["unknown"]) == (3, 3, 4, 0, 1)
        assert [(r["symbol"], r["risk_words"]) for r in found["new_risk"]] == [("000660", "횡령, 배임"), ("005930", "유상증자")]
        # One call for the list of companies, then each company by its own code, page by page.
        assert dart["calls"] == [("corpCode.xml", None, None), ("list.json", "00164779", "1"), ("list.json", "00164779", "2"), ("list.json", "00126380", "1"), ("list.json", "00126380", "2"), ("list.json", "00266961", "1")]
        rows = {d.rcept_no: d for d in db.scalars(select(Disclosure))}
        assert rows["20261128000002"].is_risk and rows["20261128000002"].rcept_dt.strftime("%Y%m%d") == day(3) and not rows["20261201000001"].is_risk
        # A second pass asks nothing: every stock was read within six hours, and the list of companies within a week.
        dart["calls"].clear()
        again = disclosures.collect_due(db, now())
        assert (again["read"], again["new"], again["listed"]) == (0, 0, 0) and dart["calls"] == []
        # Six hours later the same filings are read again and none of them is new.
        for corp in db.scalars(select(DartCorp)):
            corp.checked_at = now() - timedelta(hours=7)
        db.commit()
        later = disclosures.collect_due(db, now())
        assert (later["read"], later["new"], later["new_risk"]) == (3, 0, [])

    listed = signed_in.get("/api/disclosures").json()
    assert (listed["total"], listed["risk_words"][0], len(listed["risk_words"])) == (4, "유상증자", 8)  # the filing of 40 days ago is outside the 7 days
    assert [(d["symbol"], d["is_risk"], d["held"]) for d in listed["disclosures"]] == [("005930", False, True), ("000660", True, False), ("000660", False, False), ("005930", True, True)]
    first = listed["disclosures"][1]
    assert first["risk_words"] == ["횡령", "배임"] and first["url"] == "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261130000003"
    coverage = listed["coverage"]
    assert (coverage["has_key"], coverage["followed"], coverage["checked"], coverage["unknown"]) == (True, 4, 3, ["069500"]) and coverage["last_checked_at"]
    risk = signed_in.get("/api/disclosures", params={"risk_only": "true", "days": 30}).json()
    assert [d["rcept_no"] for d in risk["disclosures"]] == ["20261130000003", "20261128000002"]
    assert [d["symbol"] for d in signed_in.get("/api/disclosures", params={"symbol": "005930", "days": 30}).json()["disclosures"]] == ["005930", "005930"]
    assert signed_in.get("/api/disclosures", params={"symbol": "123456"}).json()["code"] == "symbol_not_found"
    assert signed_in.get("/api/disclosures", params={"days": 31}).json()["code"] == "invalid_input"


def test_a_dart_that_refuses_or_is_down_stores_nothing_and_says_why(signed_in, fake, dart):
    connect(signed_in)
    signed_in.put("/api/settings/service-keys/dart", json={"api_key": GOOD})
    dart["status"] = "020"
    with session_factory()() as db:
        found = disclosures.collect_due(db, now())
        # Over the day's calls: the first stock says so and the others are not asked.
        assert (found["read"], found["failed"], found["error"]) == (0, 1, "service_busy")
        assert db.scalars(select(DartCorp.checked_at)).all() == [None, None, None]
        dart["status"], dart["down"] = None, True
        assert disclosures.collect_due(db, now())["error"] == "service_unavailable"
    assert disclosures.risk_of("주권매매거래정지 (투자자보호)") == "거래정지" and disclosures.risk_of("사업보고서") is None
    assert disclosures.risk_of("불성실공시법인지정예고(관리종목 지정 우려)") == "관리종목, 불성실공시"


def test_the_portfolio_report_lists_filings_and_keeps_a_risk_disclosure_stock_out_of_the_proposal(signed_in, fake, dart, monkeypatch):
    account = connect(signed_in)
    seed_portfolio(account)
    signed_in.put("/api/settings/service-keys/dart", json={"api_key": GOOD})
    dart["corps"] = {"AAA": ("00000001", "가나전자"), "BBB": ("00000002", "다라반도체")}
    dart["filings"] = {"00000001": [(2, "20261129000010", "분기보고서"), (20, "20261111000011", "주요사항보고서(유상증자결정)")], "00000002": [(1, "20261130000012", "단일판매ㆍ공급계약체결")]}
    monkeypatch.setattr(service, "start", service.execute)
    report = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "portfolio"}).json()["report_id"]).json()
    assert report["status"] == "done" and report["warnings"] == ["themes", "kospi"]
    filed = report["facts"]["disclosures"]
    assert (filed["recent_days"], filed["risk_days"], filed["recent_count"]) == (7, 30, 2)
    assert filed["digest"]["groups"] == [{"label": "판매 및 공급계약", "count": 1}, {"label": "정기 보고", "count": 1}]
    assert [item["symbol"] for item in filed["digest"]["highlights"]] == ["BBB", "AAA"]
    assert [(d["name"], d["report_nm"], d["is_risk"]) for d in filed["recent"]] == [("다라반도체", "단일판매ㆍ공급계약체결", False), ("가나전자", "분기보고서", False)]
    assert [(d["name"], d["risk_words"], d["date"]) for d in filed["risk"]] == [("가나전자", ["유상증자"], (now().astimezone(KST).date() - timedelta(days=20)).isoformat())]
    assert [s["symbol"] for s in filed["checked"]] == ["AAA", "BBB"] and [s["name"] for s in filed["unchecked"]] == ["마바제약"]
    assert filed["by_stock"] == [{"symbol": "AAA", "name": "가나전자", "recent_count": 1, "risk_count": 1}, {"symbol": "BBB", "name": "다라반도체", "recent_count": 1, "risk_count": 0}]
    # The stock with the risk disclosure joins the stock under management, and neither is offered for sale.
    specific = report["facts"]["specific"]
    assert [(s["name"], s["reasons"]) for s in specific] == [("가나전자", ["위험 공시(유상증자)"]), ("마바제약", ["관리종목"])]
    assert specific[0]["risk_disclosures"][0]["rcept_no"] == "20261111000011" and specific[1]["states"] == ["관리종목"]
    assert [t["symbol"] for t in report["facts"]["rebalance"]["trades"]] == ["BBB"]
    chapter = report["body"]["chapters"]["specific"]
    assert "가나전자에 최근 30일 안에 위험 공시가 1건 있다. 보고서 이름에 유상증자가 들어 있다." in chapter and "보유 종목 2개가 최근 7일 동안 낸 공시는 2건이다." in chapter and "마바제약은 DART에" in chapter
    assert "가나전자: 위험 공시(유상증자). 제안에 넣지 않았다. 직접 판단한다." in report["body"]["checks"]
    assert report["body"]["risks"][-1]["line"] == "거래정지, 관리종목, 거래소 경고, 위험 공시(30일)"
    # What was read is kept with the report: the title, DART's address of the filing, the day and the source.
    assert {"kind": "disclosure", "title": "가나전자 주요사항보고서(유상증자결정)", "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261111000011",
            "date": (now().astimezone(KST).date() - timedelta(days=20)).isoformat(), "source": "DART", "symbol": "AAA"} in report["sources"]
    assert len(report["sources"]) == 3
    # DART down on the next request: the report is still written from what is stored, with a warning.
    dart["down"] = True
    with session_factory()() as db:
        for corp in db.scalars(select(DartCorp)):
            corp.checked_at = now() - timedelta(hours=2)
        db.commit()
    again = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "portfolio"}).json()["report_id"]).json()
    assert again["status"] == "done" and again["warnings"] == ["themes", "disclosures:service_unavailable", "kospi"] and again["facts"]["disclosures"]["recent_count"] == 2


def test_a_risk_disclosure_keeps_a_stock_out_of_the_plans_only_when_the_investor_turned_that_on(signed_in, fake, dart, monkeypatch):
    from datetime import date

    from app.models import AuditEvent, MarketDay, StrategyAssignment, TradeCandidate, TradePlan, TradePlanSkip, User, UserSetting
    from app.trading import planner
    from tests.test_backtest import history
    from tests.test_planner import assign
    from tests.test_trading import KIS, MONDAY
    from tests.test_watcher import at

    account_id = int(signed_in.post("/api/accounts", json=KIS).json()["account_id"])
    signed_in.put(f"/api/accounts/{account_id}/trading", json={"auto_enabled": True, "max_order_krw": 500_000})
    signed_in.put("/api/trading/control", json={"halted": False})
    made, _ = assign(signed_in, account_id, symbols=("005930", "000660"))
    assert made.status_code == 201
    today = MONDAY.date()
    past = lambda symbol: history(end=today)  # noqa: E731
    planned = lambda db: sorted(db.scalars(select(TradePlan.symbol).where(TradePlan.trade_date == today)))  # noqa: E731
    with session_factory()() as db:
        db.add(MarketDay(day=today, is_open=True))
        # 삼성전자 filed a rights offering ten days before, and something harmless since.
        db.add(Disclosure(rcept_no="20261120000001", rcept_dt=today - timedelta(days=10), symbol="005930", corp_name="삼성전자", report_nm="주요사항보고서(유상증자결정)", is_risk=True, risk_words="유상증자"))
        db.add(Disclosure(rcept_no="20261127000002", rcept_dt=today - timedelta(days=3), symbol="000660", corp_name="SK하이닉스", report_nm="분기보고서", is_risk=False))
        db.commit()

    # The switch is off unless the investor turns it on, and it can not be turned on without a DART key.
    assert signed_in.get("/api/settings/entry-filters").json() == {"exclude_risk_disclosures": False, "risk_words": list(disclosures.RISK_WORDS), "risk_days": 30, "dart_key": False}
    refused = signed_in.put("/api/settings/entry-filters", json={"exclude_risk_disclosures": True})
    assert (refused.status_code, refused.json()["code"]) == (409, "dart_key_required")
    assert signed_in.put("/api/settings/entry-filters", json={"exclude_risk_disclosures": False}).status_code == 200
    signed_in.put("/api/settings/service-keys/dart", json={"api_key": GOOD})
    on = signed_in.put("/api/settings/entry-filters", json={"exclude_risk_disclosures": True})
    assert on.status_code == 200 and on.json()["exclude_risk_disclosures"] is True and on.json()["dart_key"] is True

    with session_factory()() as db:
        # On: the stock with the risk disclosure gets no plan, and the record says why. The other stock is planned as always.
        assert planner.plan_day(db, at("09:00"), past) == {"made": 1, "assignments": 1}
        assert planned(db) == ["000660"]
        assert dict(db.execute(select(TradePlanSkip.symbol, TradePlanSkip.reason)).all()) == {"005930": "risk_disclosure"}
    listed = signed_in.get("/api/trading/skipped-candidates", params={"start": today.isoformat(), "end": today.isoformat()}).json()
    assert listed["counts"] == {"risk_disclosure": 1} and listed["skips"][0]["symbol"] == "005930"
    assert signed_in.get("/api/trading/skipped-candidates", params={"reason": "risk_disclosure", "start": today.isoformat(), "end": today.isoformat()}).json()["total"] == 1

    # Off again: the next round plans the stock, and its row goes.
    assert signed_in.put("/api/settings/entry-filters", json={"exclude_risk_disclosures": False}).json()["exclude_risk_disclosures"] is False
    with session_factory()() as db:
        assert planner.plan_day(db, at("09:01"), past) == {"made": 1, "assignments": 1}
        assert planned(db) == ["000660", "005930"] and db.scalars(select(TradePlanSkip)).all() == []
        assert [e.changes for e in db.scalars(select(AuditEvent).where(AuditEvent.action == "user.entry_filters").order_by(AuditEvent.audit_id))] == [
            {"exclude_risk_disclosures": [False, False]}, {"exclude_risk_disclosures": [False, True]}, {"exclude_risk_disclosures": [True, False]}]
        # A disclosure older than 30 days does not count, even with the switch on.
        db.get(Disclosure, "20261120000001").rcept_dt = today - timedelta(days=31)
        db.get(UserSetting, db.scalar(select(User.user_id))).exclude_risk_disclosures = True
        db.commit()
        assert planner.risk_disclosed(db, account_id, "005930", today) is False
        db.get(Disclosure, "20261120000001").rcept_dt = today - timedelta(days=30)
        db.commit()
        assert planner.risk_disclosed(db, account_id, "005930", today) is True and planner.risk_disclosed(db, account_id, "000660", today) is False

        # A lookup that fails, as on a database that was not migrated, keeps no stock out: the plans are made as before.
        def broken(*args, **kwargs):
            db.execute(__import__("sqlalchemy").text("SELECT * FROM a_table_that_is_not_there"))

        monkeypatch.setattr(disclosures, "between", broken)
        assert planner.risk_disclosed(db, account_id, "005930", today) is False
        assert db.scalar(select(TradePlan.plan_id).limit(1)) is not None  # the session still works after the failed statement
        monkeypatch.undo()

        # With the switch on, the collector also reads today's candidates of the investor's assignments.
        assignment = db.scalar(select(StrategyAssignment))
        db.add(TradeCandidate(assignment_id=assignment.assignment_id, trade_date=date.today(), symbol="035720", line_krw=50_000))
        db.commit()
        assert disclosures.candidates(db, date.today()) == {"035720"}
        db.get(UserSetting, db.scalar(select(User.user_id))).exclude_risk_disclosures = False
        db.commit()
        assert disclosures.candidates(db, date.today()) == set()


def test_a_new_risk_disclosure_of_a_held_stock_is_told_once_to_the_channels_that_ask_for_it(signed_in, fake, dart):
    import json

    from app import notify
    from app.models import Notification, Stock

    sent = []

    def webhook(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.host, json.loads(request.content).get("content")))
        return httpx.Response(204)

    notify.transport = httpx.MockTransport(webhook)
    try:
        connect(signed_in)  # holds NAVER and 삼성전자
        group = signed_in.post("/api/watch-groups", json={"name": "반도체"}).json()["group_id"]
        with session_factory()() as db:
            db.merge(Stock(symbol="000660", name="SK하이닉스", market="KOSPI"))
            db.commit()
        signed_in.post(f"/api/watch-groups/{group}/items", json={"symbols": ["000660"]})
        signed_in.put("/api/settings/service-keys/dart", json={"api_key": GOOD})
        assert "risk_disclosure" in signed_in.get("/api/notifications").json()["kinds"]
        wanted = signed_in.post("/api/notifications/channels", json={"url": "https://discord.com/api/webhooks/123456/abcdefWXYZ", "events": ["risk_disclosure"]})
        other = signed_in.post("/api/notifications/channels", json={"url": "https://hooks.slack.com/services/T000/B000/secretTAIL", "events": ["filled"]})
        assert wanted.status_code == 201 and wanted.json()["events"] == ["risk_disclosure"] and other.status_code == 201
        # A held stock files a capital reduction today and filed a rights offering twenty days ago. A watched stock files an embezzlement charge.
        dart["filings"] = {"00126380": [(0, "20261201000001", "감자결정"), (20, "20261111000002", "유상증자결정"), (1, "20261130000005", "분기보고서")], "00164779": [(0, "20261201000003", "횡령ㆍ배임혐의발생")]}
        with session_factory()() as db:
            found = disclosures.collect_due(db, now())
            assert (len(found["new_risk"]), found["alerts"]) == (3, 1)
            notes = db.scalars(select(Notification)).all()
            today = now().astimezone(KST).date()
            # Only the held stock, and only the filing of the last three days: the first reading of a stock goes back thirty.
            assert [(n.kind, n.text) for n in notes] == [("risk_disclosure", f"[보유 종목 위험 공시] 회사(005930) {today.month}월 {today.day}일 접수: 감자결정. 위험 낱말: 감자. https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261201000001")]
            assert notify.deliver(db) == {"sent": 1, "failed": 0, "skipped": 0}
            assert [host for host, _ in sent] == ["discord.com"]
            # Reading again finds nothing new and tells nothing twice, even if the same filing is handed over again.
            for corp in db.scalars(select(DartCorp)):
                corp.checked_at = None
            db.commit()
            assert disclosures.collect_due(db, now())["alerts"] == 0
            assert disclosures.alert(db, found["new_risk"], today) == 1 and len(db.scalars(select(Notification)).all()) == 1
    finally:
        notify.transport = None
