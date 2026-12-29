"""Where notifications go: the investor's Discord or Slack webhooks, and what was sent lately."""
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, notify
from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..models import Notification, NotificationChannel, User
from ..trading import briefing

router = APIRouter()
# One investor needs a channel or two. The limit keeps one event from fanning out without end.
CHANNEL_LIMIT = 5


def channel_body(c: NotificationChannel) -> dict:
    # The address itself never leaves the server again.
    return {"channel_id": str(c.channel_id), "kind": c.kind, "url_hint": c.url_hint, "events": [k for k in notify.KINDS if k in c.events], "enabled": c.enabled,
            "created_at": c.created_at, "last_sent_at": c.last_sent_at, "last_error": c.last_error}


def own(db: Session, user: User, channel_id: str) -> NotificationChannel:
    found = db.get(NotificationChannel, int(channel_id)) if channel_id.isdigit() else None
    if not found or found.user_id != user.user_id:
        raise ApiError(404, "channel_not_found", "channel_id")
    return found


def kinds(events: list[str]) -> list[str]:
    if set(events) - set(notify.KINDS):
        raise ApiError(422, "invalid_input", "events")
    return [k for k in notify.KINDS if k in events]


@router.get("/notifications")
def read_notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    channels = db.scalars(select(NotificationChannel).where(NotificationChannel.user_id == user.user_id).order_by(NotificationChannel.channel_id)).all()
    recent = db.scalars(select(Notification).where(Notification.user_id == user.user_id).order_by(Notification.notification_id.desc()).limit(30)).all()
    return {"channels": [channel_body(c) for c in channels], "kinds": list(notify.KINDS), "channel_limit": CHANNEL_LIMIT,
            "recent": [{"notification_id": str(n.notification_id), "created_at": n.created_at, "kind": n.kind, "text": n.text, "status": n.status, "error": n.error} for n in recent]}


class ChannelInput(BaseModel):
    url: str = Field(max_length=500)
    events: list[str]
    enabled: bool = True


@router.post("/notifications/channels", status_code=201)
def add_channel(body: ChannelInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    kind = notify.kind_of(body.url)
    if not kind:
        raise ApiError(422, "invalid_webhook", "url")
    if len(db.scalars(select(NotificationChannel.channel_id).where(NotificationChannel.user_id == user.user_id)).all()) >= CHANNEL_LIMIT:
        raise ApiError(409, "too_many_channels", "url")
    sealed, hint = notify.seal(body.url)
    made = NotificationChannel(user_id=user.user_id, kind=kind, url_ciphertext=sealed, url_hint=hint, events=kinds(body.events), enabled=body.enabled)
    db.add(made)
    db.flush()
    audit.record(db, action="notification.channel_add", outcome="succeeded", user_id=user.user_id, target_type="notification_channel", target_id=str(made.channel_id),
                 changes={"kind": [None, kind], "events": [None, made.events]})
    db.commit()
    return channel_body(made)


class ChannelChange(BaseModel):
    # Left out, the address stays.
    url: str | None = Field(default=None, max_length=500)
    events: list[str]
    enabled: bool


@router.put("/notifications/channels/{channel_id}")
def change_channel(channel_id: str, body: ChannelChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = own(db, user, channel_id)
    changes = {"events": [found.events, kinds(body.events)], "enabled": [found.enabled, body.enabled]}
    if body.url:
        kind = notify.kind_of(body.url)
        if not kind:
            raise ApiError(422, "invalid_webhook", "url")
        found.kind, (found.url_ciphertext, found.url_hint), found.last_error = kind, notify.seal(body.url), None
        changes["address"] = ["이전 주소", "새 주소"]
    found.events, found.enabled = kinds(body.events), body.enabled
    audit.record(db, action="notification.channel_change", outcome="succeeded", user_id=user.user_id, target_type="notification_channel", target_id=channel_id, changes=changes)
    db.commit()
    return channel_body(found)


@router.delete("/notifications/channels/{channel_id}", status_code=204)
def remove_channel(channel_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = own(db, user, channel_id)
    audit.record(db, action="notification.channel_remove", outcome="succeeded", user_id=user.user_id, target_type="notification_channel", target_id=channel_id)
    db.delete(found)
    db.commit()


@router.post("/notifications/channels/{channel_id}/test")
def test_channel(channel_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Sends one message now, so the investor sees the channel work before an order depends on it."""
    found = own(db, user, channel_id)
    try:
        notify.post(found, "StockPilot 시험 알림입니다\n이 메시지가 보이면 이 채널로 알림을 받을 수 있습니다.")
    except notify.NotifyError as error:
        found.last_error = str(error)
        db.commit()
        raise ApiError(502, "notification_failed", "channel_id", retryable=True, detail=str(error)) from None
    found.last_sent_at, found.last_error = now(), None
    db.commit()
    return channel_body(found)


class NotificationRecord(BaseModel):
    notification_id: str
    created_at: datetime
    kind: str = Field(description="알림의 종류. `GET /notifications`의 `kinds` 가운데 하나다.")
    text: str
    status: str = Field(description="`pending`, `sent`, `failed`, `skipped` 가운데 하나")
    attempts: int = Field(description="보내 본 횟수. 다시 보낸 횟수를 더한 값이다.")
    sent_at: datetime | None
    error: str | None = Field(description="마지막으로 실패한 사유. 주소는 들어 있지 않다.")


@router.post("/notifications/{notification_id}/deliveries", response_model=NotificationRecord)
def resend_notification(notification_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Sends one failed notification again, now. Only the message goes out: no order, fill or ledger row is made."""
    note = db.get(Notification, int(notification_id)) if notification_id.isdigit() else None
    if not note or note.user_id != user.user_id:
        raise ApiError(404, "notification_not_found", "notification_id")
    if note.status != "failed":
        raise ApiError(409, "notification_not_failed", "notification_id")
    channels = [c for c in db.scalars(select(NotificationChannel).where(NotificationChannel.user_id == user.user_id, NotificationChannel.enabled).order_by(NotificationChannel.channel_id)) if note.kind in c.events]
    if not channels:
        raise ApiError(409, "no_channel_for_kind", "notification_id")
    errors = []
    for channel in channels:
        try:
            notify.post(channel, note.text, note.kind)
            channel.last_sent_at, channel.last_error = now(), None
        except notify.NotifyError as error:
            channel.last_error = str(error)
            errors.append(str(error))
    note.attempts += 1
    if len(errors) < len(channels):
        note.status, note.sent_at, note.error = "sent", now(), errors[0] if errors else None
    else:
        note.error = errors[0]
    db.commit()
    if note.status != "sent":
        raise ApiError(502, "notification_failed", "notification_id", retryable=True, detail=note.error)
    return {"notification_id": str(note.notification_id), "created_at": note.created_at, "kind": note.kind, "text": note.text, "status": note.status, "attempts": note.attempts,
            "sent_at": note.sent_at, "error": note.error}


class BriefingSent(BaseModel):
    notification_id: str
    sent_channels: int = Field(description="브리핑을 보낸 활성 채널 수")
    text: str = Field(description="전송한 브리핑 본문")


@router.post("/notifications/daily-briefing", response_model=BriefingSent)
def send_daily_briefing(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Builds today's strategy briefing and sends it immediately to active notification channels."""
    enabled = db.scalars(
        select(NotificationChannel)
        .where(NotificationChannel.user_id == user.user_id, NotificationChannel.enabled.is_(True))
        .order_by(NotificationChannel.channel_id)
    ).all()
    if not enabled:
        raise ApiError(409, "no_active_channel", "channel_id")
    subscribed = [c for c in enabled if "daily_briefing" in (c.events or [])]
    targets = subscribed or enabled

    sent_at = now()
    text = briefing.build(db, user.user_id, sent_at.astimezone(KST).date(), "now")
    delivered = 0
    errors: list[str] = []
    for channel in targets:
        try:
            notify.post(channel, text, "daily_briefing")
            channel.last_sent_at, channel.last_error = sent_at, None
            delivered += 1
        except notify.NotifyError as error:
            channel.last_error = str(error)
            errors.append(str(error))

    note = Notification(
        user_id=user.user_id,
        kind="daily_briefing",
        text=text,
        status="sent" if delivered else "failed",
        attempts=1,
        sent_at=sent_at if delivered else None,
        error=errors[0] if errors else None,
    )
    db.add(note)
    db.commit()
    if not delivered:
        raise ApiError(502, "notification_failed", "channel_id", retryable=True, detail=errors[0] if errors else None)
    return {"notification_id": str(note.notification_id), "sent_channels": delivered, "text": text}
