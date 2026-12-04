"""Sentences written for the investor to read: why a plan went as it did, a day of plans and passed-over candidates,
and questions for looking back on a day of trades.

The server gathers the facts and a rule writes the sentences from them. When the investor chose a language model, the
model rewrites them from the same facts. A sentence of the model that holds a number it was not given is thrown away,
and when too few are left the rule's sentences stay.

Nothing here decides a stock, a quantity or an order. The planner and the executor never read a note. The facts given
to the model hold no amount of money and no account: prices of one share, percentages, names, times and counts.
"""
import json
import re
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import ai
from .auth import now
from .models import SKIP_REASONS, Account, AiNote, Fill, JournalDay, RealizedMatch, Strategy, StrategyVersion, TradePlan, TradePlanSkip, User
from .reports import writer

MAX_LINE = 140
STATES = {"waiting": "진입 대기", "entering": "진입 주문 중", "holding": "보유", "exiting": "청산 주문 중", "closed": "종료"}
CLOSES = {"expired": "신호 없이 마감", "unfilled": "진입 미체결", "stop": "손절", "trail": "추적 청산", "time": "시간 청산", "manual": "직접 종료", "refused": "주문 불가"}
HOLDS = {"halted": "전체 정지", "account_off": "계좌의 자동매수가 꺼짐", "auto_sell_off": "계좌의 자동매도가 꺼짐", "account_stopped": "계좌의 자동 중지", "account_disconnected": "계좌 연결 끊김",
         "broker_orders_unsupported": "주문을 지원하지 않는 증권사", "awaiting_reconcile": "접수를 확인 중인 주문", "stock_restricted": "거래정지나 관리종목",
         "duplicate_plan": "같은 종목의 다른 계획", "over_max_order": "주문 한 건의 최대 금액 초과", "no_buying_power": "매수 가능액 부족", "over_budget": "배정 예산 초과",
         "max_positions": "동시 보유 수 한도", "nothing_sellable": "팔 수 있는 수량 없음", "not_found_at_broker": "증권사에서 주문을 찾지 못함"}
SKIPS = {"restricted": "거래 제한 종목", "rate_product": "금리형 ETF", "risk_disclosure": "위험 공시 종목", "not_eligible": "전략 조건 미충족", "price_break": "가격 기준 변경", "no_history": "일봉 부족",
         "held": "이미 보유 중", "over_limit": "감시 한도 초과", "not_near": "선 근처에 오지 않음", "no_quote": "시세 없음"}
assert set(SKIPS) == set(SKIP_REASONS)
RULES = (
    "규칙:\n"
    "1. 숫자는 받은 사실에 있는 것만 그대로 쓴다. 새로 계산하거나 어림하지 않는다.\n"
    "2. 사라, 팔라, 유망하다 같은 권유와 전망을 쓰지 않는다. 종목, 수량, 주문을 정하거나 제안하지 않는다. 일어난 일과 그 까닭만 쓴다.\n"
    "3. 값이 null인 사실은 모르는 것이다. 지어내지 않는다.\n"
    "4. 가운뎃점과 줄표, 인터넷 주소를 쓰지 않는다. 한 문장은 80자 안쪽의 한국어다.\n"
)
SYSTEM_EXPLAIN = (
    "너는 개인 투자자의 자동매매 기록을 풀어 쓰는 편집자다. 받은 사실과 규칙이 쓴 문장을 읽고, 무엇을 왜 계획했고 왜 사지 않았는지를 사람이 읽기 쉬운 문장으로 고쳐 쓴다.\n" + RULES
    + '5. 두 문장에서 다섯 문장을 쓴다. JSON 객체 하나만 답한다. 모양은 {"lines": ["...", "..."]}이다. 다른 글을 붙이지 않는다.'
)
SYSTEM_QUESTIONS = (
    "너는 개인 투자자가 하루의 매매를 돌아보게 돕는 편집자다. 받은 그날의 매매 결과와 투자자의 메모를 읽고, 투자자가 스스로 답할 복기 질문을 쓴다.\n" + RULES
    + "5. 질문은 그날의 판단과 실제 결과의 차이를 묻는다. 답을 대신 쓰지 않는다. 질문마다 물음표로 끝낸다.\n"
    + '6. 질문 세 개나 네 개를 쓴다. JSON 객체 하나만 답한다. 모양은 {"lines": ["...?", "...?"]}이다. 다른 글을 붙이지 않는다.'
)
# An amount the investor typed into a memo, such as 1,200,000원 or 30만원. The model is not given it.
MONEY = re.compile(r"\d[\d,.]*\s*(?:억|천만|백만|만)?\s*원|\d[\d,.]*\s*(?:억|천만|백만|만)(?!\w)")
MAX_MEMO = 1500


def tidy(line: str) -> str:
    """No middle dot and no long dash, whoever wrote the sentence. The sentence keeps its end mark."""
    for code in (0xB7, 0x2014, 0x2013):  # written as numbers, so this file holds neither character
        line = line.replace(chr(code), ", ")
    return re.sub(r"\s+", " ", line).strip()


def plain_numbers(text: str) -> str:
    """12,300 is the number 12300."""
    return re.sub(r"(?<=\d),(?=\d{3})", "", text)


def allowed(*texts: str) -> set[str]:
    """The numbers a sentence may hold. 09 may be written 9."""
    found = writer.numbers(plain_numbers(" ".join(texts)))
    return found | {str(int(n)) for n in found if n.isdigit()}


def rewrite(db: Session, user: User, system: str, facts: dict, by_rule: list[str], least: int, most: int, question: bool = False) -> tuple[list[str], ai.Answer | None, list[str]]:
    """The model's sentences where enough of them hold, the rule's otherwise. Also who wrote, and what went wrong."""
    sheet = json.dumps(facts, ensure_ascii=False, default=str)
    try:
        answer = ai.ask(db, user, system, "사실:\n" + sheet + "\n\n규칙이 쓴 문장(참고):\n" + json.dumps(by_rule, ensure_ascii=False))
    except ai.AiError as error:
        return by_rule, None, ["ai:" + error.code]
    if answer is None:
        return by_rule, None, []
    try:
        written = writer._object(answer.text).get("lines")
    except ValueError:
        return by_rule, None, ["ai:not_json"]
    may = allowed(sheet, *by_rule)
    kept, warnings = [], []
    for n, line in enumerate(written if isinstance(written, list) else [], 1):
        line = tidy(line) if isinstance(line, str) else ""
        if not line or len(line) > MAX_LINE or "http" in line or "www." in line or (question and not line.endswith("?")):
            warnings.append(f"ai_line_unusable:{n}")
        elif any(found not in may for found in writer.NUMBER.findall(plain_numbers(line))):
            warnings.append(f"ai_number:{n}")
        else:
            kept.append(line)
    if len(kept) < least:
        return by_rule, None, warnings + ["ai_too_few_lines"]
    return kept[:most], answer, warnings


def save(db: Session, user: User, kind: str, day: date, plan_id: int | None, facts: dict, written: tuple[list[str], ai.Answer | None, list[str]]) -> AiNote:
    lines, answer, warnings = written
    note = find(db, user, kind, day, plan_id)
    if not note:
        note = AiNote(user_id=user.user_id, kind=kind, trade_date=day, plan_id=plan_id, lines=[])
        db.add(note)
    note.lines, note.facts, note.warnings, note.created_at = lines, json.loads(json.dumps(facts, default=str)), warnings, now()
    note.ai_provider, note.ai_model = (answer.provider, answer.model) if answer else (None, None)
    note.input_tokens, note.output_tokens = (answer.input_tokens, answer.output_tokens) if answer else (None, None)
    db.commit()
    return note


def find(db: Session, user: User, kind: str, day: date, plan_id: int | None = None) -> AiNote | None:
    if plan_id:
        return db.scalar(select(AiNote).where(AiNote.plan_id == plan_id))
    return db.scalar(select(AiNote).where(AiNote.user_id == user.user_id, AiNote.kind == kind, AiNote.trade_date == day, AiNote.plan_id.is_(None)))


def price(value) -> float | None:
    return None if value is None else round(float(value), 2)


def won(value) -> str:
    return f"{round(float(value)):,}원"


def pct(value) -> str:
    return f"{value:+.2f}%"


def strategy_of(db: Session, version_id: int | None) -> tuple[str | None, int | None]:
    version = db.get(StrategyVersion, version_id) if version_id else None
    return (db.get(Strategy, version.strategy_id).name, version.version_no) if version else (None, None)


def first(plan: TradePlan, kind: str) -> dict | None:
    return next((e.detail or {} for e in plan.events if e.kind == kind), None)


def plan_facts(db: Session, plan: TradePlan) -> dict:
    """What one plan decided and did. Prices are of one share. No budget, no quantity, no amount and no account."""
    strategy, version_no = strategy_of(db, plan.version_id)
    signal, skipped, created = first(plan, "signal"), first(plan, "signal_skipped"), first(plan, "created")
    bought = sum(i.applied_qty for i in plan.intents if i.purpose == "entry")
    sold = sum(i.applied_qty for i in plan.intents if i.purpose == "exit")
    entry, leave = price(plan.avg_entry_krw), price(plan.sold_krw / sold) if sold else None
    exit_order = next((i for i in reversed(plan.intents) if i.purpose == "exit" and i.applied_qty), None)
    return {
        "date": str(plan.trade_date), "name": plan.name or plan.symbol, "strategy": strategy, "version_no": version_no, "made_by": "assignment" if plan.assignment_id or plan.version_id else "hand",
        "state": STATES.get(plan.state, plan.state), "closed": plan.state == "closed", "close_reason": CLOSES.get(plan.close_reason or "", plan.close_reason),
        "stop_pct": float(plan.stop_pct), "trail_pct": float(plan.trail_pct), "atr_pct": (created or {}).get("atr_pct"),
        # The plan's closing time and holding days are left out: a model read the closing time as the time of the sale.
        "signal_at": (signal or {}).get("minute"), "line_price": price((signal or {}).get("line") or plan.line_price_krw), "signal_price": price((signal or skipped or {}).get("price")),
        "signal_not_bought": {"chase": "가격이 추격 상한을 넘음", "size": "예산으로 한 주도 살 수 없음"}.get((skipped or {}).get("reason"), (skipped or {}).get("reason")) if skipped else None,
        "bought": bought > 0, "avg_entry_price": entry if bought else None, "avg_exit_price": leave, "exit_reason": CLOSES.get(exit_order.reason or "", exit_order.reason) if exit_order else None,
        "return_pct": round((leave / entry - 1) * 100, 2) if bought and sold and entry and leave else None,
        "orders_held_for": list(dict.fromkeys(HOLDS.get(e.detail.get("reason"), e.detail.get("reason")) for e in plan.events if e.kind == "order_held" and e.detail and e.detail.get("reason"))),
    }


def plan_lines(f: dict) -> list[str]:
    limits = f"손절 폭은 {f['stop_pct']}%, 추적 폭은 {f['trail_pct']}%다."
    if f["strategy"]:
        lines = [f"{f['strategy']} v{f['version_no']} 전략이 {f['date']}에 {f['name']} 종목의 계획을 만들었다. {limits}"]
    else:
        lines = [f"{f['date']}에 직접 만든 {f['name']} 종목의 계획이다. {limits}"]
    if f["signal_at"]:
        lines.append(f"{f['signal_at']}에 가격이 넘어야 할 선 {won(f['line_price'])}을 넘어 진입 신호가 났다." if f["line_price"] else f"{f['signal_at']}에 진입 신호가 났다.")
    elif f["signal_not_bought"]:
        lines.append(f"진입 신호가 났지만 사지 않았다. 까닭은 {f['signal_not_bought']}이다.")
    elif f["closed"]:
        lines.append("마감할 때까지 진입 신호가 나지 않아 사지 않았다.")
    else:
        lines.append("아직 진입 신호가 나지 않았다.")
    if f["bought"] and f["avg_exit_price"] and f["return_pct"] is not None:
        lines.append(f"한 주에 평균 {won(f['avg_entry_price'])}에 사서 {f['exit_reason'] or f['close_reason'] or '청산'}으로 평균 {won(f['avg_exit_price'])}에 팔았다. 수수료와 세금을 빼기 전 수익률은 {pct(f['return_pct'])}다.")
    elif f["bought"]:
        lines.append(f"한 주에 평균 {won(f['avg_entry_price'])}에 샀고 지금 상태는 {f['state']}이다.")
    elif f["signal_at"] and f["closed"]:
        lines.append(f"매수 주문이 체결되지 않았고 계획은 {f['close_reason'] or '종료'}으로 끝났다.")
    if f["orders_held_for"]:
        lines.append("주문이 보류된 적이 있다. 까닭은 " + ", ".join(f["orders_held_for"]) + "이다.")
    return lines


def day_facts(db: Session, user: User, day: date) -> dict:
    """The plans of one day and the candidates that got no plan, over all of the investor's accounts. Names, counts and percentages."""
    accounts = db.scalars(select(Account.account_id).where(Account.user_id == user.user_id)).all() or [0]
    plans = db.scalars(select(TradePlan).where(TradePlan.account_id.in_(accounts), TradePlan.trade_date == day).order_by(TradePlan.plan_id)).all()
    rows = []
    for plan in plans:
        f = plan_facts(db, plan)
        rows.append({"name": f["name"], "strategy": f["strategy"], "state": f["state"], "close_reason": f["close_reason"], "signal": bool(f["signal_at"] or f["signal_not_bought"]),
                     "signal_not_bought": f["signal_not_bought"], "bought": f["bought"], "exit_reason": f["exit_reason"], "return_pct": f["return_pct"]})
    skips = db.execute(select(TradePlanSkip.reason, TradePlanSkip.name, TradePlanSkip.symbol).where(TradePlanSkip.account_id.in_(accounts), TradePlanSkip.trade_date == day)
                       .order_by(TradePlanSkip.symbol)).all()
    by_reason: dict[str, list[str]] = {}
    for reason, name, symbol in skips:
        by_reason.setdefault(reason, []).append(name or symbol)
    return {"date": str(day), "plans": {"total": len(rows), "signals": sum(r["signal"] for r in rows), "bought": sum(r["bought"] for r in rows), "rows": rows[:20]},
            "skipped": {"total": len(skips), "reasons": [{"reason": SKIPS[reason], "count": len(names), "examples": names[:3]}
                                                         for reason, names in sorted(by_reason.items(), key=lambda item: -len(item[1]))]}}


def day_lines(f: dict) -> list[str]:
    plans, skipped, rows = f["plans"], f["skipped"], f["plans"]["rows"]
    if plans["total"]:
        lines = [f"{f['date']}에 계획 {plans['total']}건이 만들어졌다. {plans['signals']}건에서 진입 신호가 났고 {plans['bought']}건을 샀다."]
    else:
        lines = [f"{f['date']}에는 만들어진 계획이 없다."]
    done = sorted((r for r in rows if r["return_pct"] is not None), key=lambda r: -r["return_pct"])
    if len(done) == 1:
        lines.append(f"{done[0]['name']} 종목은 {done[0]['exit_reason'] or '청산'}으로 끝났고 수익률은 {pct(done[0]['return_pct'])}다.")
    elif done:
        lines.append(f"매매가 끝난 {len(done)}건 가운데 {sum(r['return_pct'] > 0 for r in done)}건이 수익이었다. 가장 좋은 것은 {done[0]['name']} {pct(done[0]['return_pct'])}, "
                     f"가장 나쁜 것은 {done[-1]['name']} {pct(done[-1]['return_pct'])}다.")
    missed = [r for r in rows if r["signal_not_bought"]]
    if missed:
        lines.append(f"신호가 났지만 사지 않은 계획이 {len(missed)}건이다. 까닭은 " + ", ".join(dict.fromkeys(r["signal_not_bought"] for r in missed)) + "이다.")
    quiet = sum(1 for r in rows if not r["signal"] and r["state"] == STATES["closed"])
    if quiet:
        lines.append(f"{quiet}건은 진입 신호 없이 마감했다.")
    if skipped["total"]:
        top = skipped["reasons"][:3]
        lines.append(f"후보 {skipped['total']}종목은 계획이 되지 않았다. 많은 까닭부터 " + ", ".join(f"{r['reason']} {r['count']}종목" for r in top) + "이다.")
        rare = [r for r in skipped["reasons"] if r["reason"] in (SKIPS["restricted"], SKIPS["risk_disclosure"], SKIPS["held"])]
        if rare:
            lines.append(" ".join(f"{r['reason']}에 걸린 종목은 {', '.join(r['examples'])}{' 등' if r['count'] > len(r['examples']) else ''}이다." for r in rare[:2]))
    return lines


def masked(text: str) -> str:
    return MONEY.sub("(금액)", text)[:MAX_MEMO]


def journal_facts(db: Session, user: User, day: date) -> dict:
    """The trades of one day by stock, and what the investor wrote. Returns, names and counts: no amount and no account."""
    from .routers.history import day_start, user_accounts
    from .routers.records import plain

    ids = [a.account_id for a in user_accounts(db, user, [])] or [0]
    window = (day_start(day), day_start(day + timedelta(days=1)))
    fills = db.execute(select(Fill.symbol, Fill.name, Fill.side, Fill.source, func.coalesce(Fill.order_id, -Fill.fill_id)).where(Fill.account_id.in_(ids), Fill.executed_at >= window[0], Fill.executed_at < window[1])
                       .order_by(Fill.executed_at, Fill.fill_id)).all()
    matches = db.execute(select(RealizedMatch.symbol, RealizedMatch.entry_price_krw, RealizedMatch.exit_price_krw, RealizedMatch.qty)
                         .where(RealizedMatch.account_id.in_(ids), RealizedMatch.exit_at >= window[0], RealizedMatch.exit_at < window[1])).all()
    trades: dict[str, dict] = {}
    for symbol, name, side, source, order in fills:
        trade = trades.setdefault(symbol, {"name": name or symbol, "buys": set(), "sells": set(), "auto": False, "return_pct": None})
        trade["buys" if side == "buy" else "sells"].add(order)
        trade["auto"] = trade["auto"] or source == "auto"
    for symbol in trades:
        paid = sum(entry * qty for s, entry, _, qty in matches if s == symbol)
        got = sum(leave * qty for s, _, leave, qty in matches if s == symbol)
        trades[symbol]["return_pct"] = round(float(got / paid - 1) * 100, 2) if paid else None
    journal = db.scalar(select(JournalDay).where(JournalDay.user_id == user.user_id, JournalDay.trade_date == day))
    content = journal.content if journal else {}
    notes = content.get("stock_notes") or {}
    return {"date": str(day),
            "trades": [{"name": t["name"], "buy_orders": len(t["buys"]), "sell_orders": len(t["sells"]), "by": "자동매매" if t["auto"] else "직접 주문", "return_pct": t["return_pct"],
                        "note": masked(str(notes.get(symbol) or "")) or None} for symbol, t in trades.items()],
            "memo": masked(plain(str(content.get("memo") or ""))) or None, "next_plan": masked(str(content.get("next_action") or "")) or None}


def journal_lines(f: dict) -> list[str]:
    """Three or four questions. The ones about what happened that day come first."""
    trades, lines = f["trades"], []
    lost = sorted((t for t in trades if (t["return_pct"] or 0) < 0), key=lambda t: t["return_pct"])
    won_ = sorted((t for t in trades if (t["return_pct"] or 0) > 0), key=lambda t: -t["return_pct"])
    kept = [t for t in trades if t["buy_orders"] and not t["sell_orders"]]
    if not trades:
        lines.append("체결이 없는 날이다. 매매하지 않은 것은 계획한 대로였는가, 기회를 놓친 것인가?")
    if lost:
        lines.append(f"{lost[0]['name']} 종목은 {pct(lost[0]['return_pct'])}로 끝났다. 손절 기준은 사기 전에 정해 두었고 그대로 지켰는가?")
    if won_:
        lines.append(f"{won_[0]['name']} 종목은 {pct(won_[0]['return_pct'])}로 끝났다. 처음 생각한 근거대로 된 것인가, 다른 까닭으로 오른 것인가?")
    if kept:
        lines.append(f"{kept[0]['name']} 종목은 사서 들고 간다. 어떤 일이 생기면 팔기로 했는가?")
    if len(trades) >= 4:
        lines.append(f"하루에 {len(trades)}종목을 거래했다. 모두 장이 열리기 전에 계획한 매매였는가?")
    if trades and not f["memo"] and not any(t["note"] for t in trades):
        lines.append("이날은 적어 둔 메모가 없다. 주문을 내기 직전에 무엇을 보고 결정했는가?")
    if f["next_plan"]:
        lines.append("다음 거래일 계획으로 적은 것을 실제로 지켰는가?")
    for spare in ("같은 상황이 다시 오면 무엇을 다르게 하겠는가?", "이날의 결과에서 판단이 한 몫과 운이 한 몫은 각각 얼마인가?", "이날 배운 것 가운데 규칙으로 남길 것은 무엇인가?"):
        if len(lines) < 3:
            lines.append(spare)
    return lines[:4]


def explain_plan(db: Session, user: User, plan: TradePlan) -> AiNote:
    facts = plan_facts(db, plan)
    return save(db, user, "plan", plan.trade_date, plan.plan_id, facts, rewrite(db, user, SYSTEM_EXPLAIN, facts, plan_lines(facts), 2, 5))


def explain_day(db: Session, user: User, day: date, facts: dict) -> AiNote:
    return save(db, user, "trade_day", day, None, facts, rewrite(db, user, SYSTEM_EXPLAIN, facts, day_lines(facts), 2, 5))


def ask_journal(db: Session, user: User, day: date, facts: dict) -> AiNote:
    return save(db, user, "journal_questions", day, None, facts, rewrite(db, user, SYSTEM_QUESTIONS, facts, journal_lines(facts), 3, 4, question=True))
