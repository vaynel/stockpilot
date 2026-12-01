"""Notes for the investor to read: the rule writes them, a chosen model rewrites them, and a number it was not given is thrown away."""
import json
import subprocess
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from app import agents, notes
from app.models import AiNote, Fill, OrderIntent, RealizedMatch, Strategy, StrategyVersion, TradePlan, TradePlanSkip
from app.trading import executor
from tests.test_trading import MONDAY, desk, plan_of  # noqa: F401  desk is a fixture

DAY = MONDAY.date().isoformat()


def model(monkeypatch, signed_in, lines, sent):
    """Chooses Claude Code as the model and has it answer with these lines."""
    def run(args, prompt, cwd):
        sent.append(prompt)
        text = "ok" if "ok 라고만" in prompt else "```json\n" + json.dumps({"lines": lines}, ensure_ascii=False) + "\n```"
        return subprocess.CompletedProcess(args, 0, json.dumps({"is_error": False, "result": text, "usage": {"input_tokens": 500, "output_tokens": 60}, "modelUsage": {"claude-sonnet-5-5": {}}}), "")

    monkeypatch.setattr(agents, "run", run)
    monkeypatch.setattr(agents, "path_of", lambda key: "/usr/bin/claude")
    assert signed_in.post("/api/settings/service-keys/claude_code/checks").status_code < 300
    assert signed_in.put("/api/settings/ai", json={"provider": "claude_code", "model": "sonnet"}).status_code == 200


def traded(db, account):
    """A plan that bought at 84,400 and sold at 85,100 on a trail, with the signal that called for it."""
    plan = plan_of(db, account, state="closed", close_reason="trail", avg_entry_krw=84_400, bought_krw=168_800, sold_krw=170_200, line_price_krw=84_000)
    executor.event(db, plan, "created", by="assignment", atr_pct=2.1)
    executor.event(db, plan, "signal", minute="09:31", line=Decimal(84_000), price=Decimal(84_300), qty=2)
    executor.event(db, plan, "order_held", purpose="entry", reason="no_buying_power")
    db.add(OrderIntent(plan_id=plan.plan_id, account_id=account.account_id, purpose="entry", sequence=1, side="buy", symbol=plan.symbol, qty=2, limit_price_krw=84_500, status="accepted", applied_qty=2, applied_krw=168_800))
    db.add(OrderIntent(plan_id=plan.plan_id, account_id=account.account_id, purpose="exit", sequence=1, side="sell", symbol=plan.symbol, qty=2, limit_price_krw=85_000, status="accepted", applied_qty=2, applied_krw=170_200,
                       reason="trail"))
    db.commit()
    return plan


def test_a_plan_is_explained_by_rule_and_the_explanation_is_kept(desk, signed_in):
    db, account = desk
    plan = traded(db, account)
    path = f"/api/trading/plans/{plan.plan_id}/explanations"
    empty = signed_in.get(path).json()
    assert (empty["lines"], empty["writer"], empty["created_at"], empty["plan_id"]) == ([], None, None, str(plan.plan_id))
    made = signed_in.post(path)
    assert made.status_code == 201
    note = made.json()
    assert note["writer"] == "rule" and note["warnings"] == [] and note["kind"] == "plan" and note["date"] == DAY
    assert note["lines"] == [
        f"{DAY}에 직접 만든 삼성전자 종목의 계획이다. 손절 폭은 4.0%, 추적 폭은 3.0%다.",
        "09:31에 가격이 넘어야 할 선 84,000원을 넘어 진입 신호가 났다.",
        "한 주에 평균 84,400원에 사서 추적 청산으로 평균 85,100원에 팔았다. 수수료와 세금을 빼기 전 수익률은 +0.83%다.",
        "주문이 보류된 적이 있다. 까닭은 매수 가능액 부족이다.",
    ]
    assert signed_in.get(path).json() == note
    # Asking again keeps one note for the plan. The facts kept with it hold no budget, quantity or account.
    assert signed_in.post(path).status_code == 201
    db.expire_all()
    kept = db.scalars(select(AiNote)).all()
    assert len(kept) == 1 and not {"budget_krw", "qty", "account_id", "bought_krw"} & set(kept[0].facts)
    assert "168800" not in json.dumps(kept[0].facts) and account.account_alias not in json.dumps(kept[0].facts, ensure_ascii=False)
    assert signed_in.get("/api/trading/plans/999999/explanations").json()["code"] == "plan_not_found"
    assert signed_in.post("/api/trading/plans/999999/explanations").status_code == 404
    # Writing a note changed nothing about the plan and made no order.
    db.refresh(plan)
    assert (plan.state, plan.close_reason, len(plan.intents)) == ("closed", "trail", 2)


def test_a_chosen_model_rewrites_and_a_sentence_with_its_own_number_is_thrown_away(desk, signed_in, monkeypatch):
    db, account = desk
    plan = traded(db, account)
    sent = []
    model(monkeypatch, signed_in, ["삼성전자는 9시 31분에 84,000원 선을 넘어 신호가 났다.", "평균 84,400원에 사서 85,100원에 팔아 0.83% 수익이었다.", "내일은 5% 더 오를 것이다.",
                                    "매수 가능액이 모자라 주문이 한 번 보류됐다" + chr(0xB7) + "그 뒤 체결됐다."], sent)  # the middle dot is written as a number
    note = signed_in.post(f"/api/trading/plans/{plan.plan_id}/explanations").json()
    assert (note["writer"], note["ai_provider"], note["ai_model"]) == ("ai", "claude_code", "claude-sonnet-5-5")
    assert note["lines"] == ["삼성전자는 9시 31분에 84,000원 선을 넘어 신호가 났다.", "평균 84,400원에 사서 85,100원에 팔아 0.83% 수익이었다.", "매수 가능액이 모자라 주문이 한 번 보류됐다, 그 뒤 체결됐다."]
    assert note["warnings"] == ["ai_number:3"]
    # The model was given prices of one share and percentages. No amount of the plan and no account.
    prompt = sent[-1]
    assert "84400" in prompt and "168800" not in prompt and "1000000" not in prompt and account.account_alias not in prompt
    # Too few sentences hold: the rule's stay. A model that fails: the rule's stay, with a warning.
    model(monkeypatch, signed_in, ["내일은 5% 더 오를 것이다.", "삼성전자 계획이다."], sent)
    fallen = signed_in.post(f"/api/trading/plans/{plan.plan_id}/explanations").json()
    assert fallen["writer"] == "rule" and fallen["warnings"] == ["ai_number:1", "ai_too_few_lines"] and len(fallen["lines"]) == 4
    monkeypatch.setattr(agents, "run", lambda args, prompt, cwd: subprocess.CompletedProcess(args, 1, "not json", "boom"))
    failed = signed_in.post(f"/api/trading/plans/{plan.plan_id}/explanations").json()
    assert failed["writer"] == "rule" and failed["warnings"] == ["ai:agent_failed"]


def test_a_day_is_explained_with_its_plans_and_the_candidates_that_got_none(desk, signed_in):
    db, account = desk
    path = f"/api/trading/days/{DAY}/explanations"
    nothing = signed_in.post(path)
    assert (nothing.status_code, nothing.json()["code"]) == (409, "nothing_to_explain")
    later = signed_in.post(f"/api/trading/days/{(MONDAY.date() + timedelta(days=3)).isoformat()}/explanations")
    assert (later.status_code, later.json()["code"]) == (422, "future_date")
    traded(db, account)
    quiet = plan_of(db, account, symbol="000660", state="closed", close_reason="expired")
    quiet.name = "SK하이닉스"
    signed_in.get("/api/strategies")  # the listing seeds the built-in strategies
    strategy = db.scalar(select(Strategy))
    version = db.scalar(select(StrategyVersion).where(StrategyVersion.strategy_id == strategy.strategy_id))
    for symbol, name, reason in (("035420", "NAVER", "not_near"), ("051910", "LG화학", "not_near"), ("023440", "제일제강", "restricted")):
        db.add(TradePlanSkip(account_id=account.account_id, version_id=version.version_id, trade_date=MONDAY.date(), symbol=symbol, name=name, reason=reason))
    db.commit()
    made = signed_in.post(path)
    assert made.status_code == 201
    assert made.json()["lines"] == [
        f"{DAY}에 계획 2건이 만들어졌다. 1건에서 진입 신호가 났고 1건을 샀다.",
        "삼성전자 종목은 추적 청산으로 끝났고 수익률은 +0.83%다.",
        "1건은 진입 신호 없이 마감했다.",
        "후보 3종목은 계획이 되지 않았다. 많은 까닭부터 선 근처에 오지 않음 2종목, 거래 제한 종목 1종목이다.",
        "거래 제한 종목에 걸린 종목은 제일제강이다.",
    ]
    read = signed_in.get(path).json()
    assert read["lines"] == made.json()["lines"] and read["kind"] == "trade_day" and read["plan_id"] is None
    assert db.scalar(select(TradePlan.state).where(TradePlan.symbol == "000660")) == "closed"


def test_review_questions_come_from_the_day_and_the_model_gets_no_amount(desk, signed_in, monkeypatch):
    db, account = desk
    path = f"/api/journal/days/{DAY}/questions"
    assert signed_in.post(path).json()["code"] == "nothing_to_review"
    for n, (symbol, name, side, price) in enumerate((("005930", "삼성전자", "buy", 84_400), ("005930", "삼성전자", "sell", 82_000), ("000660", "SK하이닉스", "buy", 190_000))):
        db.add(Fill(account_id=account.account_id, fill_key=f"k{n}", executed_at=MONDAY - timedelta(minutes=30 - n), symbol=symbol, name=name, side=side, qty=3, price_krw=price, amount_krw=price * 3, source="broker",
                    granularity="single"))
    db.add(RealizedMatch(account_id=account.account_id, symbol="005930", entry_source="broker", exit_source="broker", method="personal", exit_at=MONDAY - timedelta(minutes=29), entry_price_krw=84_400, exit_price_krw=82_000,
                         qty=3, gross_pnl_krw=-7_200, net_pnl_krw=-7_700))
    db.commit()
    made = signed_in.post(path)
    assert made.status_code == 201
    assert made.json()["writer"] == "rule" and made.json()["lines"] == [
        "삼성전자 종목은 -2.84%로 끝났다. 손절 기준은 사기 전에 정해 두었고 그대로 지켰는가?",
        "SK하이닉스 종목은 사서 들고 간다. 어떤 일이 생기면 팔기로 했는가?",
        "이날은 적어 둔 메모가 없다. 주문을 내기 직전에 무엇을 보고 결정했는가?",
    ]
    assert signed_in.put(f"/api/journal/days/{DAY}", json={"memo": "급하게 따라 샀다. 253,200원을 넣었고 30만원까지만 쓰기로 했었다.", "next_action": "선을 넘기 전에는 사지 않는다", "status": "saved"}).status_code == 200
    sent = []
    model(monkeypatch, signed_in, ["삼성전자를 급하게 따라 산 까닭은 무엇이었는가?", "2.84% 손실에서 손절 기준은 지켜졌는가?", "SK하이닉스는 어떤 조건에서 팔 것인가?", "손실은 7,700원이었다.", "다음에는 무엇을 다르게 하겠는가?"], sent)
    note = signed_in.post(path).json()
    assert note["writer"] == "ai" and note["lines"] == ["삼성전자를 급하게 따라 산 까닭은 무엇이었는가?", "2.84% 손실에서 손절 기준은 지켜졌는가?", "SK하이닉스는 어떤 조건에서 팔 것인가?", "다음에는 무엇을 다르게 하겠는가?"]
    assert note["warnings"] == ["ai_line_unusable:4"]
    prompt = sent[-1]
    assert "급하게 따라 샀다" in prompt and "(금액)" in prompt
    for hidden in ("253,200", "30만원", "253200", "7700", "7200", "84400", account.account_alias):
        assert hidden not in prompt
    assert signed_in.get(path).json() == note and db.scalar(select(AiNote.kind)) == "journal_questions"
    # The journal itself is as it was written.
    assert signed_in.get(f"/api/journal/days/{DAY}").json()["memo"].startswith("급하게 따라 샀다")


def test_numbers_are_read_with_their_commas_and_leading_zeros():
    assert {"12300", "9", "09", "31", "4.0", "4"} <= notes.allowed('{"line": 12300.0, "at": "09:31", "stop": 4.0}')
    assert notes.plain_numbers("12,300원과 1,234,567원, 그리고 3, 4") == "12300원과 1234567원, 그리고 3, 4"
    assert notes.masked("1,200,000원 넣고 30만 더, 3번 샀다") == "(금액) 넣고 (금액) 더, 3번 샀다"
