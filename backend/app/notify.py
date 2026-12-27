"""Messages to the investor's Discord or Slack: orders, fills, automatic stops, a watcher that stopped, a risk disclosure of a held stock and the public offerings of the day.

A notification is stored in the transaction of the change that caused it (`emit`), so it exists exactly when the change
does. `deliver` sends the stored ones afterwards. The watcher calls it every minute and the collector every five, so a
dead watcher does not silence the message that says it is dead.

A notification never causes an order. Sending one again sends only the message.
"""
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import now
from .models import Notification, NotificationChannel
from .security import decrypt_json, encrypt_json, mask_tail

# What a channel can ask for, in the order the screen lists them.
KINDS = ("order_sent", "order_accepted", "order_rejected", "filled", "order_cancelled", "account_stopped", "daily_briefing", "public_offer", "paper_signal", "watcher_stalled", "risk_disclosure", "job_failed")
# A message that failed this often is given up.
ATTEMPTS = 5
# A message older than this is not sent any more: by then it would mislead more than it tells.
TOO_OLD = timedelta(hours=12)
HOSTS = {"discord.com": "discord", "discordapp.com": "discord", "ptb.discord.com": "discord", "canary.discord.com": "discord", "hooks.slack.com": "slack"}
PATHS = {"discord": "/api/webhooks/", "slack": "/services/"}
# Tests replace this to answer webhook calls without the network.
transport = None


class NotifyError(Exception):
    pass


def kind_of(url: str) -> str | None:
    """discord or slack for a webhook address of theirs, None for anything else. The server posts to no other host."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    kind = HOSTS.get(parts.hostname or "")
    if parts.scheme != "https" or not kind or parts.username or port not in (None, 443) or not parts.path.startswith(PATHS[kind]) or len(parts.path) <= len(PATHS[kind]):
        return None
    return kind


def seal(url: str) -> tuple[bytes, str]:
    url = url.strip()
    return encrypt_json({"url": url}), mask_tail(url)


def post(channel: NotificationChannel, text: str) -> None:
    """Sends one message to one channel, or raises NotifyError with a reason that holds no part of the address."""
    url = decrypt_json(channel.url_ciphertext)["url"]
    body = {"content": text[:1900]} if channel.kind == "discord" else {"text": text[:3000]}
    try:
        with httpx.Client(transport=transport, timeout=10) as client:
            response = client.post(url, json=body)
    except httpx.HTTPError as error:
        raise NotifyError(type(error).__name__) from None
    if response.status_code >= 300:
        raise NotifyError(f"HTTP {response.status_code}")


def emit(db: Session, user_id: int, kind: str, text: str, account_id: int | None = None, dedupe: str | None = None) -> None:
    """Stores a notification in the caller's transaction."""
    if dedupe and db.scalar(select(Notification.notification_id).where(Notification.dedupe_key == dedupe)):
        return
    db.add(Notification(user_id=user_id, account_id=account_id, kind=kind, text=text, dedupe_key=dedupe))


def deliver(db: Session, limit: int = 50, *, kind: str | None = None) -> dict[str, int]:
    """Sends the stored notifications, oldest first. A channel that fails keeps the message for the next call."""
    count = {"sent": 0, "failed": 0, "skipped": 0}
    pending = select(Notification).where(Notification.status == "pending")
    if kind is not None:
        pending = pending.where(Notification.kind == kind)
    for note in db.scalars(pending.order_by(Notification.notification_id).limit(limit).with_for_update(skip_locked=True)).all():
        channels = [c for c in db.scalars(select(NotificationChannel).where(NotificationChannel.user_id == note.user_id, NotificationChannel.enabled)) if note.kind in c.events]
        if not channels or note.created_at < now() - TOO_OLD:
            note.status = "skipped"
            count["skipped"] += 1
            continue
        errors = []
        for channel in channels:
            try:
                post(channel, note.text)
                channel.last_sent_at, channel.last_error = now(), None
            except NotifyError as error:
                channel.last_error = str(error)
                errors.append(str(error))
        note.attempts += 1
        if len(errors) < len(channels):
            # It reached at least one channel. Sending it again would repeat it there.
            note.status, note.sent_at, note.error = "sent", now(), errors[0] if errors else None
            count["sent"] += 1
        else:
            note.error = errors[0]
            if note.attempts >= ATTEMPTS:
                note.status = "failed"
            count["failed"] += 1
    db.commit()
    return count
