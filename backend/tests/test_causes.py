"""Why things moved: the week's news from Tavily, and the two lines a chosen AI writes from the headlines alone."""
import json
import subprocess
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app import agents, external
from app.auth import now
from app.db import session_factory
from app.models import PositionDaily, User
from app.reports import causes, news, service

from .test_reports import connect, last_monday, seed_week
from .test_services import GOOD


@pytest.fixture
def tavily():
    """A Tavily that answers a search from `state["results"]`: a list of (title, address, RFC 2822 day, score, content) by a word of the query."""
    state = {"results": {}, "asked": [], "status": 200}

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.tavily.com" and request.headers["authorization"] == "Bearer " + GOOD
        if request.url.path == "/usage":
            return httpx.Response(200, json={})
        asked = json.loads(request.content)
        state["asked"].append(asked)
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"detail": {"error": "no"}})
        rows = next((rows for word, rows in state["results"].items() if word in asked["query"]), [])
        return httpx.Response(200, json={"query": asked["query"], "results": [{"title": t, "url": u, "published_date": d, "score": s, "content": c} for t, u, d, s, c in rows]})

    external.transport = httpx.MockTransport(answer)
    yield state
    external.transport = None


def stamp(day) -> str:
    return day.strftime("%a, %d %b %Y 06:00:00 GMT")


def seed(signed_in, tavily):
    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday)
    with session_factory()() as db:
        for day, close, value in ((monday - timedelta(days=3), 80_000, 800_000), (monday + timedelta(days=4), 84_000, 840_000)):
            db.add(PositionDaily(account_id=account, trade_date=day, symbol="005930", name="삼성전자", position_qty=10, avg_price_krw=78_000, close_price_krw=close, value_krw=value, valuation_pnl_krw=value - 780_000))
        db.commit()
    wednesday = monday + timedelta(days=2)
    tavily["results"] = {
        "반도체 생산": [("반도체 장비주 강세, 미국 수출 규제 완화 기대", "https://news.example.com/a1", stamp(wednesday), 0.8, "미국이 수출 규제를 완화한다는 보도에 장비주가 올랐다. 외국인이 3일 연속 순매수했다."),
                   ("무관한 글", "https://blog.example.com/x", stamp(wednesday), 0.05, "점수가 낮다"), ("지난달 기사", "https://news.example.com/old", stamp(monday - timedelta(days=20)), 0.9, "기간 밖")],
        "조선": [("조선주 수주 소식", "https://www.news.example.com/b1", "not a date", 0.7, "대형 수주가 이어졌다")],
        "2차전지": [("2차전지 약세, 전기차 수요 둔화", "https://news.example.com/c1", stamp(wednesday), 0.6, "유럽 판매가 줄었다")],
        "삼성전자": [("삼성전자 목표가 상향", "https://news.example.com/d1", stamp(wednesday), 0.9, "증권사가 목표가를 올렸다"), ("삼성전자 3분기 영업이익 12조", "https://news.example.com/d2", stamp(wednesday), 0.8, "영업이익이 12조 원을 넘었다")],
        "증시 일정": [("다음 주 증시 일정 총정리", "https://news.example.com/s1", stamp(monday + timedelta(days=5)), 0.7, f"미국 고용보고서는 {(monday + timedelta(days=10)).day}일에 나온다. FOMC는 그다음 주 수요일이다.")],
    }
    assert signed_in.put("/api/settings/service-keys/tavily", json={"api_key": GOOD}).status_code == 200
    return monday


def ask(signed_in, monday) -> dict:
    return signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "weekly", "week": monday.isoformat()}).json()["report_id"]).json()


def test_news_is_searched_for_what_moved_and_the_ai_writes_causes_from_the_headlines_only(signed_in, fake, tavily, monkeypatch):
    monday = seed(signed_in, tavily)
    monkeypatch.setattr(service, "start", service.execute)
    tavily["results"]["반도체 생산"].append(("주말 보도", "https://news.example.com/weekend", stamp(monday + timedelta(days=5)), 0.9, "주가 집계 이후에 나온 소식"))
    # A Tavily key and no AI: the headlines are kept as sources, nothing is explained, and the report says why.
    plain = ask(signed_in, monday)
    assert plain["status"] == "done" and plain["writer"] == "rule"
    assert [w for w in plain["warnings"] if "news" in w or "why" in w] == ["why:no_ai"]
    assert [(q["query"], q["topic"], q["start_date"]) for q in tavily["asked"]][:4] == [("반도체 생산 관련주 강세 이유", "news", monday.isoformat()), ("조선 관련주 강세 이유", "news", monday.isoformat()),
                                                                                   ("2차전지 관련주 약세 이유", "news", monday.isoformat()), ("삼성전자 005930 실적 공시 수주 이슈", "news", monday.isoformat())]
    assert not any("주가" in q["query"] for q in tavily["asked"])
    # The low score and the article of last month are dropped. A day that can not be read stays unknown.
    assert [(s["about"], s["title"], s["date"], s["source"], s["used"]) for s in plain["sources"]][:2] == [("반도체 생산", "반도체 장비주 강세, 미국 수출 규제 완화 기대", (monday + timedelta(days=2)).isoformat(), "news.example.com", False),
                                                                                                       ("조선", "조선주 수주 소식", None, "news.example.com", False)]
    # The fifth search is for next week's schedule, in the papers from Thursday on.
    assert (tavily["asked"][4]["query"], tavily["asked"][4]["start_date"]) == ("다음 주 증시 일정 경제지표 발표", (monday + timedelta(days=3)).isoformat())
    assert plain["facts"]["next"]["news_schedule"] | {"note": None} == {"label": "뉴스에서 찾은 다음 주 일정", "note": None, "news": 1, "items": []}
    assert len(plain["sources"]) == 6 and plain["sources"][-1]["about"] == "다음 주 일정" and plain["facts"]["market"]["theme_ranks"]["up"][0]["why"] is None
    assert plain["facts"]["why"]["explained"] == 0 and [s["news"] for s in plain["facts"]["why"]["searched"]] == [1, 1, 1, 2]

    sent = []

    def run(args, prompt, cwd):
        sent.append(prompt)
        if "ok 라고만" in prompt:
            text = "ok"
        elif "항목과 뉴스" in prompt:
            text = json.dumps({"items": {
                "up1": {"lines": ["미국의 수출 규제 완화 기대로 장비주가 올랐다.", "외국인이 3일 연속 순매수했다"], "refs": [1]},
                "up2": {"lines": ["수주가 30% 늘었다"], "refs": [1]},  # 30 is in no headline
                "down1": {"lines": ["전기차 수요 둔화로 약세"], "refs": []},  # names no headline
                "held1": {"lines": ["3분기 영업이익이 12조 원을 넘었다" + chr(0xB7) + "목표가 상향"], "refs": [2, 9, 1]},
            }, "schedule": [
                {"date": (monday + timedelta(days=10)).isoformat(), "label": "미국 고용보고서 발표.", "ref": 1},
                {"date": (monday + timedelta(days=16)).isoformat(), "label": "FOMC", "ref": 1},  # the week after next
                {"date": (monday + timedelta(days=8)).isoformat(), "label": "미국 물가", "ref": 1},  # the article prints no such day
                {"date": (monday + timedelta(days=10)).isoformat(), "label": "근거 없는 일정", "ref": 7},
            ]}, ensure_ascii=False)
        else:
            text = json.dumps({"goal": "목표에 조금 못 미친 한 주"}, ensure_ascii=False)
        return subprocess.CompletedProcess(args, 0, json.dumps({"is_error": False, "result": text, "usage": {"input_tokens": 500, "output_tokens": 50}, "modelUsage": {"claude-sonnet-5-5": {}}}), "")

    monkeypatch.setattr(agents, "run", run)
    monkeypatch.setattr(agents, "path_of", lambda key: "/usr/bin/claude")
    signed_in.post("/api/settings/service-keys/claude_code/checks")
    signed_in.put("/api/settings/ai", json={"provider": "claude_code", "model": "sonnet"})
    report = ask(signed_in, monday)
    up, down = report["facts"]["market"]["theme_ranks"]["up"], report["facts"]["market"]["theme_ranks"]["down"]
    assert up[0]["why"] == "미국의 수출 규제 완화 기대로 장비주가 올랐다\n외국인이 3일 연속 순매수했다"
    assert up[0]["why_sources"] == [{"title": "반도체 장비주 강세, 미국 수출 규제 완화 기대", "url": "https://news.example.com/a1", "date": (monday + timedelta(days=2)).isoformat(), "source": "news.example.com"}]
    # A number of the model's own and a cause without a headline are thrown away.
    assert (up[1]["why"], up[1]["why_sources"], down[0]["why"]) == (None, [], None)
    held = report["facts"]["holdings"][0]
    # The middle dot is not kept, and only the headlines that exist are named, in the order given.
    assert held["why"] == "3분기 영업이익이 12조 원을 넘었다, 목표가 상향" and [s["url"] for s in held["why_sources"]] == ["https://news.example.com/d2", "https://news.example.com/d1"]
    # The card of four movers names the same theme and gets the same cause.
    assert [(m["name"], m["why"]) for m in report["facts"]["movers"]][:2] == [("반도체 생산", up[0]["why"]), ("2차전지", None)]
    assert report["facts"]["why"]["explained"] == 2 and "뉴스가 그렇게 설명했다" in report["facts"]["why"]["note"]
    assert [w for w in report["warnings"] if "why" in w or "news" in w or "schedule" in w] == ["ai_schedule_dropped:3", "ai_number:why:조선", "ai_why_no_source:2차전지"]
    assert sorted(s["url"] for s in report["sources"] if s["used"]) == ["https://news.example.com/a1", "https://news.example.com/d1", "https://news.example.com/d2", "https://news.example.com/s1"]
    # Next week's schedule from the news: only the day the article prints, inside next week, with its article. The computed expiry days stay where they were.
    ahead = report["facts"]["next"]["news_schedule"]
    assert [(e["date"], e["label"], e["source"]["url"]) for e in ahead["items"]] == [((monday + timedelta(days=10)).isoformat(), "미국 고용보고서 발표", "https://news.example.com/s1")]
    assert "공식 일정표가 아니" in ahead["note"] and report["facts"]["next"]["schedule"] == plain["facts"]["next"]["schedule"]
    assert (report["writer"], report["ai_model"]) == ("claude_code", "claude-sonnet-5-5")
    # The model got names, the week's change and the headlines. It got no amount of money.
    asked = next(p for p in sent if "항목과 뉴스" in p)
    assert '"change_pct": 5.0' in asked and "삼성전자 목표가 상향" in asked and "value_krw" not in asked and "840000" not in asked and "pnl" not in asked
    # Titles and causes are two calls, and the report counts the tokens of both.
    with session_factory()() as db:
        from app.models import Report
        stored = db.scalar(select(Report))
        assert (stored.input_tokens, stored.output_tokens) == (1000, 100)


def test_a_refused_tavily_key_stops_the_searches_and_the_report_is_still_written(signed_in, fake, tavily, monkeypatch):
    monday = seed(signed_in, tavily)
    monkeypatch.setattr(service, "start", service.execute)
    tavily["status"] = 401
    report = ask(signed_in, monday)
    assert report["status"] == "done" and "news:key_refused" in report["warnings"] and "news" not in report["warnings"]
    assert len(tavily["asked"]) == 1 and report["sources"] == [] and report["facts"]["why"]["explained"] == 0
    # Searches that find nothing say so once.
    tavily["status"], tavily["results"] = 200, {}
    assert [w for w in ask(signed_in, monday)["warnings"] if w.startswith("news")] == ["news:empty"]
    with pytest.raises(news.NewsError) as busy:
        tavily["status"] = 432
        news.search(GOOD, "반도체", monday, monday)
    assert busy.value.code == "service_busy"


def test_without_a_tavily_key_the_facts_have_no_cause_keys(signed_in, fake):
    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday)
    with session_factory()() as db:
        from app.reports import weekly
        found = weekly.facts(db, db.scalar(select(User)), monday, now().date())
        assert causes.read_news(db, db.scalar(select(User)), found, now().date()) == (None, [])
    assert "why" not in found and "why" not in found["market"]["theme_ranks"]["up"][0] and "news_schedule" not in found["next"]
