"""What the language model writes in a report, and the check of what it wrote.

The model gets facts and writes sentences. It does not get amounts of money: a title needs none. Every number in what
it writes must be one it was given. A sentence with another number is thrown away and the rule's sentence stays.
"""
import json
import re

from sqlalchemy.orm import Session

from .. import ai
from ..models import User

TITLE_KEYS = ("goal", "weeks", "market", "movers", "trades", "next")
MAX_TITLE = 40
SYSTEM = (
    "너는 개인 투자자의 주간 운용 리포트에 제목을 붙이는 편집자다. 받은 사실만으로 부분마다 결론 한 줄을 쓴다.\n"
    "규칙:\n"
    "1. 숫자는 받은 사실에 있는 것만 그대로 쓴다. 새로 계산하거나 어림하지 않는다.\n"
    "2. 사라, 팔라, 유망하다 같은 권유와 전망을 쓰지 않는다. 일어난 일만 쓴다.\n"
    "3. 제목 하나는 28자 안쪽의 한국어 한 줄이다. 마침표를 찍지 않는다. 가운뎃점과 줄표를 쓰지 않는다.\n"
    "4. 값이 null인 사실은 모르는 것이다. 지어내지 않는다.\n"
    "5. JSON 객체 하나만 답한다. 키는 goal, weeks, market, movers, trades, next이고 값은 제목이다. 다른 글을 붙이지 않는다."
)
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def numbers(sheet: str) -> set[str]:
    """The numbers a sentence may hold: the ones in what the model was given. A whole number may be written without its ".0"."""
    found = set(NUMBER.findall(sheet))
    return found | {n[:-2] for n in found if n.endswith(".0")}


def brief(f: dict) -> dict:
    """The facts a title is written from: returns, counts and names. No amount of money and no account."""
    goal, trades, market = f["goal"], f["trades"], f["market"]
    return {
        "week": f["week"]["label"],
        "goal": {"return_pct": goal["return_pct"], "goal_pct": goal["goal_pct"], "reached": goal["reached"], "gap_pct": goal["gap_pct"]},
        "weeks": {"returns_pct": [w["return_pct"] for w in f["weeks"]["rows"]], "measured": f["weeks"]["measured"], "positive": f["weeks"]["positive"], "reached_goal": f["weeks"]["reached"]},
        "market": {
            "indices": [{"name": i["name"], "change_pct": i["change"]} for i in market["indices"] or []] or None,
            "leading_themes_by_day": [t["name"] for t in market["themes"]],
            "investors_100m_krw": market["investors"],
            "quotes": [{"name": t["name"], "change": t["change"], "unit": t["unit"]} for t in market["tiles"] or []] or None,
        },
        "movers": {"themes_up": market["theme_ranks"]["up"], "themes_down": market["theme_ranks"]["down"],
                   "holdings": [{"name": h["name"], "change_pct": h["change_pct"], "new": h["new"]} for h in f["holdings"]]},
        "trades": {"count": trades["count"], "wins": trades["wins"], "losses": trades["losses"], "win_rate_pct": trades["win_rate_pct"], "payoff": trades["payoff"],
                   "best": trades["best"] and {"name": trades["best"]["name"], "return_pct": trades["best"]["return_pct"]},
                   "worst": trades["worst"] and {"name": trades["worst"]["name"], "return_pct": trades["worst"]["return_pct"]},
                   "auto_plans": {"total": f["plans"]["total"], "bought": f["plans"]["bought"]}},
        "next": {"schedule": [{"date": str(s["date"]), "label": s["label"]} for s in f["next"]["schedule"]], "night_futures_pct": f["next"]["night_futures_pct"],
                 "cash_pct": (f["next"]["carry"] or {}).get("cash_pct")},
    }


def _object(text: str) -> dict:
    """The JSON object in an answer, with or without a code fence around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object")
    found = json.loads(text[start:end + 1])
    if not isinstance(found, dict):
        raise ValueError("not an object")
    return found


def clean(title: str) -> str:
    """The project writes no middle dot and no long dash, whoever wrote the sentence."""
    for code in (0xB7, 0x2014, 0x2013):  # written as numbers, so this file holds neither character
        title = title.replace(chr(code), ", ")
    return re.sub(r"\s+", " ", title).strip().rstrip(".")


def titles(db: Session, user: User, facts: dict, by_rule: dict) -> tuple[dict, ai.Answer | None, list[str]]:
    """The six titles: the model's where it wrote one that holds, the rule's elsewhere. Also who wrote, and what went wrong.

    No model chosen: the rule's titles, no warning. A model that fails: the rule's titles and a warning.
    """
    given = brief(facts)
    sheet = json.dumps(given, ensure_ascii=False, default=str)
    try:
        answer = ai.ask(db, user, SYSTEM, "사실:\n" + sheet + "\n\n규칙으로 만든 제목(참고):\n" + json.dumps(by_rule, ensure_ascii=False))
    except ai.AiError as error:
        return by_rule, None, ["ai:" + error.code]
    if answer is None:
        return by_rule, None, []
    try:
        written = _object(answer.text)
    except ValueError:
        return by_rule, None, ["ai:not_json"]
    allowed = numbers(sheet + " " + " ".join(by_rule.values()))
    found, warnings = dict(by_rule), []
    for key in TITLE_KEYS:
        title = written.get(key)
        if not isinstance(title, str) or not clean(title) or len(clean(title)) > MAX_TITLE:
            warnings.append("ai_title_missing:" + key)
        elif any(n not in allowed for n in NUMBER.findall(title)):
            warnings.append("ai_number:" + key)
        else:
            found[key] = clean(title)
    return found, answer if found != by_rule else None, warnings
