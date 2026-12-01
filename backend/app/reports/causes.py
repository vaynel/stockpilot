"""Why things moved in the week, as the news tells it: the themes that rose and fell most and the investor's holdings that moved most.

The server picks what to explain and searches the news of the week for each. The chosen language model then writes
two lines for each from the headlines alone. A line is kept only when every number in it was given and it names the
headlines it rests on. The cause is what the news said, not something the server confirmed.
"""
import json
from datetime import date, timedelta

from sqlalchemy.orm import Session

from .. import ai, external
from ..models import User
from . import news, writer

THEMES_UP, THEMES_DOWN, HOLDINGS = 2, 2, 2
# A holding that moved less than this in the week is not searched for.
MIN_MOVE_PCT = 3.0
MAX_LINE = 60
NOTE = "까닭은 그 주의 뉴스가 그렇게 설명했다는 뜻이다. 서버가 인과를 확인한 것이 아니다."
SYSTEM = (
    "너는 개인 투자자의 주간 리포트에서 '이번 주에 움직인 것'의 까닭을 쓰는 편집자다. 항목마다 그 주의 뉴스 제목과 요약을 받는다.\n"
    "규칙:\n"
    "1. 받은 뉴스가 말한 까닭만 쓴다. 뉴스가 그 항목의 움직임을 설명하지 않으면 그 항목의 lines를 빈 배열로 둔다. 지어내지 않는다.\n"
    "2. 숫자는 받은 사실과 뉴스에 있는 것만 그대로 쓴다. 새로 계산하거나 어림하지 않는다.\n"
    "3. 사라, 팔라, 유망하다 같은 권유와 전망을 쓰지 않는다. 일어난 일만 쓴다.\n"
    "4. 항목 하나에 두 줄까지 쓴다. 한 줄은 40자 안쪽의 한국어다. 마침표를 찍지 않는다. 가운뎃점과 줄표, 인터넷 주소를 쓰지 않는다.\n"
    "5. refs에는 그 줄들의 근거가 된 뉴스의 번호(no)를 적는다. 근거 없는 줄은 버려진다.\n"
    '6. JSON 객체 하나만 답한다. 모양은 {"items": {"<id>": {"lines": ["...", "..."], "refs": [1]}}}이다. 다른 글을 붙이지 않는다.'
)


def picks(facts: dict) -> list[dict]:
    """What the report explains: the two themes that rose most, the two that fell most, and the two holdings that moved most."""
    ranks = facts["market"]["theme_ranks"]
    found = [{"id": f"up{n}", "kind": "theme", "row": row, "query": f"{row['name']} 관련주 강세 이유"} for n, row in enumerate(ranks["up"][:THEMES_UP], 1)]
    found += [{"id": f"down{n}", "kind": "theme", "row": row, "query": f"{row['name']} 관련주 약세 이유"} for n, row in enumerate(ranks["down"][:THEMES_DOWN], 1)]
    moved = sorted((h for h in facts["holdings"] if h["change_pct"] is not None and abs(h["change_pct"]) >= MIN_MOVE_PCT), key=lambda h: -abs(h["change_pct"]))
    # The query of MyFin that brings news and not quote pages: the name, the code, and what makes news of a company.
    found += [{"id": f"held{n}", "kind": "stock", "row": row, "query": f"{row['name']} {row['symbol']} 실적 공시 수주 이슈"} for n, row in enumerate(moved[:HOLDINGS], 1)]
    return found


def read_news(db: Session, user: User, facts: dict, until: date) -> tuple[list[dict] | None, list[str]]:
    """Searches the week's news for each pick. None without a Tavily key: the report is then written as it was before news."""
    key = external.key_of(db, user.user_id, "tavily")
    if not key:
        return None, []
    found, warnings = picks(facts), []
    start = date.fromisoformat(str(facts["week"]["start"]))
    for item in found:
        item["news"] = []
        if warnings:
            continue  # the key was refused or the searches are used up: the next search would end the same way
        try:
            # Two more days: the weekend papers are the ones that sum the week up.
            item["news"] = news.search(key, item["query"], start, min(until, date.fromisoformat(str(facts["week"]["end"])) + timedelta(days=2)))
        except news.NewsError as error:
            warnings.append("news:" + error.code)
    if found and not warnings and not any(item["news"] for item in found):
        warnings.append("news:empty")
    for row in facts["market"]["theme_ranks"]["up"] + facts["market"]["theme_ranks"]["down"] + facts["holdings"]:
        row["why"], row["why_sources"] = None, []
    facts["why"] = {"note": NOTE, "searched": [{"id": item["id"], "kind": item["kind"], "name": item["row"]["name"], "news": len(item["news"])} for item in found], "explained": 0}
    return found, warnings


def sheet(items: list[dict]) -> dict:
    """What the model is given: names, the week's change and the headlines. No amount of money."""
    return {item["id"]: {"kind": item["kind"], "name": item["row"]["name"], "change_pct": item["row"]["change_pct"],
                         "news": [{"no": n, "title": x["title"], "summary": x["snippet"], "date": str(x["date"]) if x["date"] else "날짜 미확인", "source": x["source"]} for n, x in enumerate(item["news"], 1)]}
            for item in items if item["news"]}


def explain(db: Session, user: User, facts: dict, items: list[dict]) -> tuple[ai.Answer | None, list[str]]:
    """Has the chosen model write the cause of each pick that has news, and puts what holds into the facts. Returns who wrote and what went wrong."""
    given = sheet(items)
    if not given:
        return None, []
    try:
        answer = ai.ask(db, user, SYSTEM, "항목과 뉴스:\n" + json.dumps(given, ensure_ascii=False))
    except ai.AiError as error:
        return None, ["ai_why:" + error.code]
    if answer is None:
        return None, ["why:no_ai"]
    try:
        written = writer._object(answer.text).get("items")
    except ValueError:
        written = None
    if not isinstance(written, dict):
        return None, ["ai_why:not_json"]
    warnings, kept = [], 0
    for item in items:
        mine = written.get(item["id"])
        if item["id"] not in given or not isinstance(mine, dict) or not mine.get("lines"):
            continue  # no news, or the model found no cause in it
        lines = [writer.clean(line) for line in mine["lines"] if isinstance(line, str) and writer.clean(line)][:2]
        refs = [n for n in mine.get("refs") or [] if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(item["news"])]
        allowed = writer.numbers(json.dumps(given[item["id"]], ensure_ascii=False))
        if not lines or any(len(line) > MAX_LINE or "http" in line or "www." in line for line in lines):
            warnings.append("ai_why_unusable:" + item["row"]["name"])
        elif any(n not in allowed for line in lines for n in writer.NUMBER.findall(line)):
            warnings.append("ai_number:why:" + item["row"]["name"])
        elif not refs:
            warnings.append("ai_why_no_source:" + item["row"]["name"])
        else:
            item["row"]["why"] = "\n".join(lines)
            item["row"]["why_sources"] = [{k: item["news"][n - 1][k] for k in ("title", "url", "date", "source")} for n in dict.fromkeys(refs)]
            kept += 1
    facts["why"]["explained"] = kept
    # The older card of four movers shows the same causes where it names the same theme or stock.
    for mover in facts["movers"]:
        match = next((i["row"] for i in items if i["row"].get("why") and (i["row"].get("symbol") == mover.get("symbol") if mover["kind"] == "stock" else i["kind"] == "theme" and i["row"]["name"] == mover["name"])), None)
        if match:
            mover["why"] = match["why"]
    return (answer if kept else None), warnings


def sources(items: list[dict]) -> list[dict]:
    """Every headline that was read, with whether a cause rests on it."""
    used = {s["url"] for item in items for s in item["row"].get("why_sources") or []}
    return [{"kind": "news", "title": x["title"], "url": x["url"], "date": x["date"], "source": x["source"], "about": item["row"]["name"], "used": x["url"] in used} for item in items for x in item["news"]]
