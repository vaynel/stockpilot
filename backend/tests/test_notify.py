"""Notifications: where they may go, what causes one, and that a channel that fails keeps the message."""
import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app import collect, notify
from app.db import session_factory
from app.models import Notification, NotificationChannel
from app.trading import executor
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
        box["sent"].append((request.url.host, data.get("content") or data.get("text")))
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
    assert hooks["sent"] == [("discord.com", "[한투 계좌] 삼성전자 진입 매수 주문 접수: 3주, 지정가 84,500원")]
    assert notify.deliver(db) == {"sent": 0, "failed": 0, "skipped": 0}

    fill(fake, intent.broker_order_no, 3, 84_400)
    executor.settle(db, account)
    notify.deliver(db)
    assert hooks["sent"][-1] == ("discord.com", "[한투 계좌] 삼성전자 매수 전량 체결: 3주, 84,400원, 금액 253,200원\n이유: 직접 요청한 매수\n"
                                                "보유: 3주, 평단 84,400원, 손절선 81,024원")

    # The sale says why it was made and what it earned against the average price.
    sale = executor.new_intent(db, plan, "exit", 3, 86_000, reason="stop", why="손절, 손절선 81,024원 아래로 내려옴")
    db.commit()
    executor.send(db, sale.intent_id)
    fill(fake, sale.broker_order_no, 3, 81_000)
    executor.settle(db, account)
    notify.deliver(db)
    assert hooks["sent"][-1][1] == ("[한투 계좌] 삼성전자 매도 전량 체결: 3주, 81,000원, 금액 243,000원\n이유: 손절, 손절선 81,024원 아래로 내려옴\n"
                                    "이번 매도 손익: -10,200원 (-4.03%), 평단 84,400원 기준, 수수료와 세금 차감 전\n계획 전체 손익: -10,200원 (-4.03%), 모두 팔아 계획 종료")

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
    assert "주문 거절" in hooks["sent"][4][1] and hooks["sent"][-1][1].startswith("[한투 계좌] 자동 중지: 주문 거절 3회 연속.")


def test_a_failing_channel_keeps_the_message_and_gives_up_after_five_tries(desk, hooks, signed_in):
    db, account = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["filled"]})
    notify.emit(db, account.user_id, "filled", "첫 번째")
    notify.emit(db, account.user_id, "order_accepted", "아무 채널도 원하지 않음")
    db.commit()
    hooks["broken"].add("discord.com")
    assert notify.deliver(db) == {"sent": 0, "failed": 1, "skipped": 1}
    hooks["broken"].clear()
    assert notify.deliver(db) == {"sent": 1, "failed": 0, "skipped": 0} and hooks["sent"] == [("discord.com", "첫 번째")]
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
    assert len(hooks["sent"]) == 1 and hooks["sent"][0][1].startswith("감시 프로세스가 멈췄습니다. 마지막 실행 11월 30일 09:58.")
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
    assert [text for _, text in hooks["sent"]] == ["[한투 계좌] 삼성전자 진입 매수 주문 전송: 10주, 지정가 20,000원, 전송 10:00:00\n이유: 직접 요청한 매수", "[한투 계좌] 삼성전자 진입 매수 주문 접수: 10주, 지정가 20,000원"]

    fill(fake, intent.broker_order_no, 4, 19_900)
    executor.settle(db, account)  # applies the fill and asks the broker to withdraw the rest
    notify.deliver(db)
    assert hooks["sent"][-1][1] == ("[한투 계좌] 삼성전자 매수 부분 체결: 4주, 19,900원, 금액 79,600원 (주문 10주 가운데 4주 체결)\n"
                                    "이유: 직접 요청한 매수\n보유: 4주, 평단 19,900원, 손절선 19,104원")
    # The request alone tells nothing. The message comes when the broker's list shows that nothing is left open.
    assert "cancel_requested" in [e.kind for e in db.get(type(plan), plan.plan_id).events] and len(hooks["sent"]) == 3
    executor.settle(db, account)
    executor.settle(db, account)
    notify.deliver(db)
    assert [text for _, text in hooks["sent"][3:]] == [f"[한투 계좌] 삼성전자 진입 매수 주문 취소 확정: 취소 6주, 체결 4주, 주문번호 {intent.broker_order_no}"]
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
    assert hooks["sent"] == [("discord.com", "실패한 알림")] and fake.placed == []
    # Without a channel that wants the kind there is nowhere to send it.
    db.expire_all()
    first = db.get(Notification, first.notification_id)
    first.status = "failed"
    db.commit()
    channel = signed_in.get("/api/notifications").json()["channels"][0]
    signed_in.put(f"/api/notifications/channels/{channel['channel_id']}", json={"events": ["order_sent"], "enabled": True})
    assert signed_in.post(f"/api/notifications/{first.notification_id}/deliveries").json()["code"] == "no_channel_for_kind"
