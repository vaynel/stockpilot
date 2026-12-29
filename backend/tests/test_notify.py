"""Notifications: where they may go, what causes one, and that a channel that fails keeps the message."""
import json
import re
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app import collect, notify, wording
from app.brokers.base import KST
from app.db import session_factory
from app.models import Notification, NotificationChannel, Strategy, StrategyAssignment, StrategyVersion, TradePlanSkip
from app.trading import briefing, executor
from tests.test_trading import MONDAY, desk, fill, plan_of  # noqa: F401  desk is a fixture

DISCORD = "https://discord.com/api/webhooks/123456/abcdefWXYZ"
SLACK = "https://hooks.slack.com/services/T000/B000/secretTAIL"


@pytest.fixture
def hooks():
    """Answers webhook calls. `sent` collects (host, text). A host in `broken` answers 500."""
    box = {"sent": [], "broken": set()}

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host in box["broken"]:
            return httpx.Response(500)
        data = json.loads(request.content)
        # A card as text: its sentence, its cells as `name=value` with ` |` after one that stands beside others, and the small print.
        blocks = [line for e in data.get("embeds", []) for line in (re.sub(r"^(\S+) (.+)$", r"\1 **\2**", e["title"]), e.get("description"), " ".join(f"{f['name']}={f['value']}".replace("\n", "/") + (" |" if f["inline"] else "") for f in e.get("fields", []) if f["name"] != "\u200b"),
                                                                    e.get("footer", {}).get("text")) if line]
        box["sent"].append((request.url.host, data.get("text") or "\n".join(blocks)))
        return httpx.Response(204)

    notify.transport = httpx.MockTransport(answer)
    yield box
    notify.transport = None


def test_channel_takes_only_webhook_addresses_and_never_shows_one_again(signed_in, hooks):
    for bad in ("http://discord.com/api/webhooks/1/a", "https://example.com/api/webhooks/1/a", "https://discord.com/other", "https://hooks.slack.com/services/",
                "https://user@discord.com/api/webhooks/1/a", "https://discord.com:8443/api/webhooks/1/a", "https://127.0.0.1/api/webhooks/1/a", "not an address"):
        refused = signed_in.post("/api/notifications/channels", json={"url": bad, "events": ["filled"]})
        assert refused.status_code == 422 and refused.json()["code"] == "invalid_webhook", bad
    assert signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["nonsense"]}).status_code == 422
    made = signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["filled", "account_stopped"]})
    assert made.status_code == 201, made.text
    channel = made.json()
    assert (channel["kind"], channel["url_hint"], channel["events"], channel["enabled"]) == ("discord", "••••WXYZ", ["filled", "account_stopped"], True)
    listed = signed_in.get("/api/notifications").json()
    assert "abcdef" not in json.dumps(listed) and listed["kinds"] == list(notify.KINDS)
    with session_factory()() as db:
        assert b"abcdef" not in bytes(db.scalar(select(NotificationChannel)).url_ciphertext)

    tested = signed_in.post(f"/api/notifications/channels/{channel['channel_id']}/test")
    assert tested.status_code == 200 and tested.json()["last_sent_at"] and hooks["sent"][0][0] == "discord.com"
    hooks["broken"].add("discord.com")
    failed = signed_in.post(f"/api/notifications/channels/{channel['channel_id']}/test")
    assert failed.status_code == 502 and failed.json() == {"code": "notification_failed", "field": "channel_id", "retryable": True, "detail": "HTTP 500"}
    assert signed_in.get("/api/notifications").json()["channels"][0]["last_error"] == "HTTP 500"

    changed = signed_in.put(f"/api/notifications/channels/{channel['channel_id']}", json={"url": SLACK, "events": ["watcher_stalled"], "enabled": False}).json()
    assert (changed["kind"], changed["url_hint"], changed["events"], changed["enabled"], changed["last_error"]) == ("slack", "••••TAIL", ["watcher_stalled"], False, None)
    actions = [e["action"] for e in signed_in.get("/api/audit?group=notification").json()["events"]]
    assert actions == ["notification.channel_change", "notification.channel_add"]
    assert "secretTAIL" not in signed_in.get("/api/audit").text
    assert signed_in.delete(f"/api/notifications/channels/{channel['channel_id']}").status_code == 204
    assert signed_in.get("/api/notifications").json()["channels"] == []


def test_orders_fills_and_stops_are_told_once_to_the_channels_that_asked(desk, fake, hooks, signed_in):
    db, account = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["order_accepted", "filled", "account_stopped"]})
    signed_in.post("/api/notifications/channels", json={"url": SLACK, "events": ["order_rejected"]})
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 3, 84_500)
    db.commit()
    assert executor.send(db, intent.intent_id) == "accepted"
    assert hooks["sent"] == []  # stored with the order, sent by the next delivery
    # The message that the order was sent is stored too. No channel asked for it here, so it is not sent.
    assert notify.deliver(db) == {"sent": 1, "failed": 0, "skipped": 1}
    assert hooks["sent"] == [("discord.com", "📝 **매수 주문: 삼성전자 3주, 84,500원**\n주문 가격=84,500원 | 수량=3주 | 주문 금액=253,500원 | 이유=직접 요청한 매수\n한투 계좌")]
    assert notify.deliver(db) == {"sent": 0, "failed": 0, "skipped": 0}

    fill(fake, intent.broker_order_no, 3, 84_400)
    executor.settle(db, account)
    notify.deliver(db)
    assert hooks["sent"][-1] == ("discord.com", "🛒 **샀습니다: 삼성전자 3주, 253,200원**\n산 돈=253,200원 | 산 가격=84,400원 | 수량=3주 | "
                                                "손절 가격=81,024원 | 가진 수량=3주 | 이유=직접 요청한 매수\n한투 계좌")

    # The sale says why it was made and what it earned against the average price.
    sale = executor.new_intent(db, plan, "exit", 3, 86_000, reason="stop", why="손절, 손절선 81,024원 아래로 내려옴")
    db.commit()
    executor.send(db, sale.intent_id)
    fill(fake, sale.broker_order_no, 3, 81_000)
    executor.settle(db, account)
    notify.deliver(db)
    assert hooks["sent"][-1][1] == ("📉 **팔았습니다: 삼성전자 3주, -10,200원 (-4.03%)**\n손익=-10,200원 | 수익률=-4.03% | 수량=3주 | 산 가격=84,400원 | 판 가격=81,000원 | 판 돈=243,000원 | "
                                    "이유=손절선 81,024원 아래로 내려갔습니다\n한투 계좌. 수수료와 세금을 빼기 전입니다.")

    # A refused order goes to the channel that asked for refusals. Three in a row stop the account.
    fake.order_mode = "reject"
    for symbol in ("000660", "005380", "036630"):
        other = plan_of(db, account, symbol=symbol)
        again = executor.new_intent(db, other, "entry", 1, 10_000)
        db.commit()
        executor.send(db, again.intent_id)
    count = notify.deliver(db)
    assert count == {"sent": 4, "failed": 0, "skipped": 3}
    assert [host for host, _ in hooks["sent"][4:]] == ["hooks.slack.com", "hooks.slack.com", "hooks.slack.com", "discord.com"]
    assert "주문 거절" in hooks["sent"][4][1] and hooks["sent"][-1][1].startswith("⚠️ **새 매수를 멈췄습니다: 주문 거절 3회 연속**")


def test_a_failing_channel_keeps_the_message_and_gives_up_after_five_tries(desk, hooks, signed_in):
    db, account = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["filled"]})
    notify.emit(db, account.user_id, "filled", "첫 번째")
    notify.emit(db, account.user_id, "order_accepted", "아무 채널도 원하지 않음")
    db.commit()
    hooks["broken"].add("discord.com")
    assert notify.deliver(db) == {"sent": 0, "failed": 1, "skipped": 1}
    hooks["broken"].clear()
    assert notify.deliver(db) == {"sent": 1, "failed": 0, "skipped": 0} and hooks["sent"] == [("discord.com", "🛒 **첫 번째**")]
    hooks["broken"].add("discord.com")
    notify.emit(db, account.user_id, "filled", "두 번째")
    db.commit()
    for _ in range(notify.ATTEMPTS):
        notify.deliver(db)
    statuses = {n.text: (n.status, n.attempts) for n in db.scalars(select(Notification))}
    assert statuses == {"첫 번째": ("sent", 2), "아무 채널도 원하지 않음": ("skipped", 0), "두 번째": ("failed", 5)}
    recent = signed_in.get("/api/notifications").json()["recent"]
    assert [(n["text"], n["status"]) for n in recent][0] == ("두 번째", "failed")


def test_a_stopped_watcher_is_told_once_per_stop_and_only_during_the_market(desk, hooks, signed_in):
    db, account = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["watcher_stalled"]})
    executor.control(db).watcher_seen_at = MONDAY - timedelta(minutes=2)
    db.commit()
    assert collect.check_watcher(db, MONDAY) is False
    late = MONDAY + timedelta(minutes=10)
    assert collect.check_watcher(db, late) is True and collect.check_watcher(db, late + timedelta(minutes=5)) is True
    notify.deliver(db)
    assert len(hooks["sent"]) == 1 and hooks["sent"][0][1].startswith("⚠️ **자동 매도가 멈췄습니다**\n마지막으로 돈 때=11월 30일 09:58")
    # Outside the watcher's hours and on a weekend a quiet watcher is normal.
    assert collect.check_watcher(db, MONDAY.replace(hour=16)) is False and collect.check_watcher(db, MONDAY - timedelta(days=1)) is False
    # It ran again and stopped again: that is a new stop.
    executor.control(db).watcher_seen_at = late + timedelta(minutes=6)
    db.commit()
    assert collect.check_watcher(db, late + timedelta(minutes=20)) is True
    assert notify.deliver(db)["sent"] == 1


def test_sending_and_a_confirmed_cancel_are_each_told_once(desk, fake, hooks, signed_in):
    """Ten shares are sent, four fill, the rest is withdrawn: sent, accepted, partly filled and cancelled, one message each."""
    db, account = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": list(notify.KINDS)})
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 10, 20_000)
    db.commit()
    assert executor.send(db, intent.intent_id) == "accepted" and executor.send(db, intent.intent_id) == "accepted"
    notify.deliver(db)
    # Sent and taken is one message.
    assert [text for _, text in hooks["sent"]] == ["📝 **매수 주문: 삼성전자 10주, 20,000원**\n주문 가격=20,000원 | 수량=10주 | 주문 금액=200,000원 | 이유=직접 요청한 매수\n한투 계좌"]

    fill(fake, intent.broker_order_no, 4, 19_900)
    executor.settle(db, account)  # applies the fill and asks the broker to withdraw the rest
    notify.deliver(db)
    assert hooks["sent"][-1][1] == ("🛒 **일부 샀습니다: 삼성전자 4주, 79,600원**\n산 돈=79,600원 | 산 가격=19,900원 | 수량=4주 | 손절 가격=19,104원 | 가진 수량=4주 | "
                                    "체결된 수량=10주 가운데 4주 | 이유=직접 요청한 매수\n한투 계좌")
    # The request alone tells nothing. The message comes when the broker's list shows that nothing is left open.
    assert "cancel_requested" in [e.kind for e in db.get(type(plan), plan.plan_id).events] and len(hooks["sent"]) == 2
    executor.settle(db, account)
    executor.settle(db, account)
    notify.deliver(db)
    assert [text for _, text in hooks["sent"][2:]] == ["↩️ **매수 주문 취소: 삼성전자 6주**\n그 전에 4주는 체결됐습니다.\n한투 계좌"]
    kinds = [n.kind for n in db.scalars(select(Notification).order_by(Notification.notification_id))]
    assert kinds == ["order_sent", "order_accepted", "filled", "order_cancelled"]


def test_an_order_whose_answer_was_lost_is_told_as_sent_once(desk, fake, hooks, signed_in):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 3, 84_500)
    db.commit()
    fake.order_mode = "lost"
    assert executor.send(db, intent.intent_id) == "unknown"
    fake.order_mode = "accept"
    executor.reconcile(db, account)
    assert db.get(type(intent), intent.intent_id).status == "accepted"
    kinds = [n.kind for n in db.scalars(select(Notification).order_by(Notification.notification_id))]
    assert kinds == ["order_sent", "order_rejected", "order_accepted"]
    # A call that never reached the broker is not told as sent.
    other = plan_of(db, account, symbol="000660")
    held = executor.new_intent(db, other, "entry", 1, 10_000)
    db.commit()
    fake.down = True
    assert executor.send(db, held.intent_id) == "held"
    assert db.scalar(select(Notification).where(Notification.dedupe_key == f"order_sent:{held.intent_id}")) is None


def test_a_notification_that_can_not_be_stored_does_not_stop_the_order(desk, fake, monkeypatch, caplog):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 3, 84_500)
    db.commit()

    def broken(*args, **kwargs):
        raise RuntimeError("no room")

    monkeypatch.setattr(notify, "emit", broken)
    assert executor.send(db, intent.intent_id) == "accepted" and len(fake.placed) == 1
    fill(fake, intent.broker_order_no, 3, 84_400)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.held_qty) == ("holding", 3) and db.scalars(select(Notification)).all() == []
    assert "notification order_sent was not stored" in caplog.text


def test_a_failed_notification_is_sent_again_by_hand_and_nothing_else_happens(desk, fake, hooks, signed_in):
    db, account = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["filled"]})
    notify.emit(db, account.user_id, "filled", "실패한 알림")
    notify.emit(db, account.user_id, "filled", "보낸 알림")
    db.commit()
    first, second = db.scalars(select(Notification).order_by(Notification.notification_id)).all()
    first.status, first.attempts, first.error, second.status = "failed", notify.ATTEMPTS, "HTTP 500", "sent"
    db.commit()
    assert signed_in.post(f"/api/notifications/{second.notification_id}/deliveries").json()["code"] == "notification_not_failed"
    assert signed_in.post("/api/notifications/999999/deliveries").status_code == 404
    hooks["broken"].add("discord.com")
    again = signed_in.post(f"/api/notifications/{first.notification_id}/deliveries")
    assert again.status_code == 502 and again.json()["code"] == "notification_failed"
    hooks["broken"].clear()
    done = signed_in.post(f"/api/notifications/{first.notification_id}/deliveries")
    assert done.status_code == 200 and (done.json()["status"], done.json()["attempts"], done.json()["error"]) == ("sent", notify.ATTEMPTS + 2, None)
    assert hooks["sent"] == [("discord.com", "🛒 **실패한 알림**")] and fake.placed == []
    # Without a channel that wants the kind there is nowhere to send it.
    db.expire_all()
    first = db.get(Notification, first.notification_id)
    first.status = "failed"
    db.commit()
    channel = signed_in.get("/api/notifications").json()["channels"][0]
    signed_in.put(f"/api/notifications/channels/{channel['channel_id']}", json={"events": ["order_sent"], "enabled": True})
    assert signed_in.post(f"/api/notifications/{first.notification_id}/deliveries").json()["code"] == "no_channel_for_kind"


def test_daily_briefing_emits_at_open_and_close_once_and_can_be_sent_now(desk, hooks, signed_in):
    db, account = desk
    # Without any enabled channel, manual briefing returns 409 no_active_channel.
    none_yet = signed_in.post("/api/notifications/daily-briefing")
    assert none_yet.status_code == 409 and none_yet.json()["code"] == "no_active_channel"

    # Seed one active strategy assignment with a plan and one skip on MONDAY.
    strat = Strategy(key="breakout_test", name="테스트 돌파", description="")
    db.add(strat)
    db.flush()
    ver = StrategyVersion(strategy_id=strat.strategy_id, version_no=1, params={}, status="passed")
    db.add(ver)
    db.flush()
    assign = StrategyAssignment(account_id=account.account_id, version_id=ver.version_id, universe="bars_all", budget_krw=1_000_000, max_positions=2, enabled=True)
    db.add(assign)
    db.flush()
    plan = plan_of(db, account)
    plan.assignment_id = assign.assignment_id
    db.add(TradePlanSkip(account_id=account.account_id, assignment_id=assign.assignment_id, version_id=ver.version_id, symbol="000660", name="SK하이닉스", trade_date=MONDAY.date(), reason="not_near"))
    db.commit()

    # Add a channel subscribed to daily_briefing.
    made = signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["daily_briefing"]})
    assert made.status_code == 201

    day = MONDAY.date()
    # Closed market or before 09:10 emits nothing.
    assert briefing.emit_due(db, datetime(day.year, day.month, day.day, 9, 15, tzinfo=KST), market_is_open=False) == 0
    assert briefing.emit_due(db, datetime(day.year, day.month, day.day, 9, 5, tzinfo=KST), market_is_open=True) == 0

    # At 09:10 emits open briefing once; repeating at 09:15 deduplicates.
    assert briefing.emit_due(db, datetime(day.year, day.month, day.day, 9, 10, tzinfo=KST), market_is_open=True) == 1
    assert briefing.emit_due(db, datetime(day.year, day.month, day.day, 9, 15, tzinfo=KST), market_is_open=True) == 0
    db.commit()
    assert notify.deliver(db) == {"sent": 1, "failed": 0, "skipped": 0}
    open_text = hooks["sent"][-1][1]
    assert open_text.startswith("📊 **11월 30일 장 시작: ") and "테스트 돌파 v1" in open_text
    assert "\u00b7" not in open_text

    # At 15:35 emits close briefing once; repeating at 15:36 deduplicates.
    assert briefing.emit_due(db, datetime(day.year, day.month, day.day, 15, 35, tzinfo=KST), market_is_open=True) == 1
    assert briefing.emit_due(db, datetime(day.year, day.month, day.day, 15, 36, tzinfo=KST), market_is_open=True) == 0
    db.commit()
    assert notify.deliver(db) == {"sent": 1, "failed": 0, "skipped": 0}
    assert "장 마감" in hooks["sent"][-1][1]

    # Manual immediate send delivers right away and stores a sent notification record.
    manual = signed_in.post("/api/notifications/daily-briefing")
    assert manual.status_code == 200, manual.text
    body = manual.json()
    assert body["sent_channels"] == 1 and " 지금: " in body["text"].split("\n")[0]
    assert "\u00b7" not in body["text"]
    assert body["text"].split("\n")[0] in hooks["sent"][-1][1]


def test_orders_and_fills_that_wait_together_are_one_message(desk, fake, hooks, signed_in):
    """Two sales leave at the closing auction: one message for both orders. Both fill: one message with a block for each."""
    db, account = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": list(notify.KINDS)})
    plans = [plan_of(db, account), plan_of(db, account, symbol="000660")]
    plans[1].name = "SK하이닉스"
    why = "시간 청산, 15:20 보유 마감 (단타 v3)"
    for plan in plans:
        plan.state, plan.held_qty, plan.avg_entry_krw, plan.bought_krw = "holding", 3, 10_000, 30_000
        intent = executor.new_intent(db, plan, "exit", 3, 9_900, reason="time", why=why)
        executor._tell_order(db, "order_sent", intent, plan, account)
        executor._tell_order(db, "order_accepted", intent, plan, account)
    db.commit()
    assert notify.deliver(db) == {"sent": 2, "failed": 0, "skipped": 2}
    assert [text for _, text in hooks["sent"]] == [
        f"📝 **매도 주문 2건**\n{plans[0].name}=3주/9,900원 | SK하이닉스=3주/9,900원 | 이유=당일 매매라 15:20에 정리합니다\n한투 계좌, 전략: 단타 v3"]
    for name, sign in (("가나", "+"), ("다라", "-")):
        notify.emit(db, account.user_id, "filled", f"팔았습니다: {name} 3주, {sign}1,300원 ({sign}1.00%)\n손익: {sign}1,300원\n판 돈: 9,000원\n계좌: 한투 계좌")
    notify.emit(db, account.user_id, "filled", "팔았습니다: 마바 1주, +200원 (+2.00%)\n손익: +200원\n계좌: 한투 계좌")
    db.commit()
    notify.deliver(db)
    assert len(hooks["sent"]) == 2 and hooks["sent"][-1][1] == "💰 **팔았습니다 3건, 합계 +200원**\n가나=+1,300원 (+1.00%)/3주 | 다라=-1,300원 (-1.00%)/3주 | 마바=+200원 (+2.00%)/1주 |\n한투 계좌"


def test_a_card_keeps_three_columns():
    """Discord spreads two cells over the row, so a third empty one holds the columns. A long cell takes the row for itself."""
    _, fields = notify.cells(["손익: +1원", "수익률: +1%", "이유: 손절", "수량: 1주", "참고: https://example.com/a: b"])
    assert [(f["name"], f["inline"]) for f in fields] == [("손익", True), ("수익률", True), ("\u200b", True), ("이유", False), ("수량", True), ("참고", False)]
    assert notify.cells(["한 문장입니다", "https://dart.fss.or.kr/x"]) == ("한 문장입니다\nhttps://dart.fss.or.kr/x", [])


def test_a_sale_that_keeps_missing_is_told_twice_and_then_kept_quiet(desk, hooks, signed_in):
    db, account = desk
    plan = plan_of(db, account)
    plan.state, plan.held_qty, plan.avg_entry_krw = "holding", 3, 10_000
    for price in (10_000, 9_900, 9_800, 9_700):
        intent = executor.new_intent(db, plan, "exit", 3, price, reason="time", why="시간 청산, 15:20 보유 마감 (단타 v3)")
        intent.sent_at = executor.now()
        executor._tell_order(db, "order_accepted", intent, plan, account)
        intent.status = "done"
        db.commit()
    texts = [n.text.split("\n")[0] for n in db.scalars(select(Notification).order_by(Notification.notification_id))]
    assert texts == [f"매도 주문: {plan.name} 3주, 10,000원", f"다시 매도 주문: {plan.name} 3주, 9,900원"]


def test_reasons_are_said_in_plain_words():
    said = {
        "시간 청산, 15:20 보유 마감 (단타 v3)": ("당일 매매라 15:20에 정리합니다", "단타 v3"),
        "손절, 손절선 24,940원 (평단 대비 -1.5%) 아래로 내려옴 (단타 v3)": ("손절선 24,940원 (산 가격보다 -1.5%) 아래로 내려갔습니다", "단타 v3"),
        "추적 청산, 고점 84,000원 뒤 보호선 82,000원 (평단 대비 +2.0%) 아래로 내려옴 (돌파 v2)": ("84,000원까지 오른 뒤 보호선 82,000원 (산 가격보다 +2.0%) 아래로 내려갔습니다", "돌파 v2"),
        "VWAP 위 모멘텀 돌파, 기준 13,320원, 손절 -1.5% (추세 v1)": ("오늘 평균 거래가 위에서 힘이 붙어 13,320원 돌파", "추세 v1"),
        "직접 요청한 매수": ("직접 요청한 매수", ""),
    }
    assert {why: wording.split(why) for why in said} == said
