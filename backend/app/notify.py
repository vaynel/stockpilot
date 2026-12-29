"""Messages to the investor's Discord or Slack: orders, fills, automatic stops, a watcher that stopped, a risk disclosure of a held stock and the public offerings of the day.

A notification is stored in the transaction of the change that caused it (`emit`), so it exists exactly when the change
does. `deliver` sends the stored ones afterwards. The watcher calls it every minute and the collector every five, so a
dead watcher does not silence the message that says it is dead.

A notification never causes an order. Sending one again sends only the message.
"""
import re
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import now
from .models import Notification, NotificationChannel
from .security import decrypt_json, encrypt_json, mask_tail
from .wording import FOOT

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


# The bar beside a Discord message. A profit is red and a loss is blue, as on the screens. Trouble is amber, the rest grey.
UP, DOWN, TROUBLE, PLAIN = 0xE11D48, 0x2563EB, 0xF59E0B, 0x94A3B8
ICONS = {"order_sent": "📝", "order_accepted": "📝", "order_cancelled": "↩️", "daily_briefing": "📊", "public_offer": "📅", "paper_signal": "🧪"}
TROUBLES = ("order_rejected", "account_stopped", "watcher_stalled", "risk_disclosure", "job_failed")
ORDERS = ("order_sent", "order_accepted")
# Discord takes 25 cells in one card. The stocks leave room for what they share.
TOGETHER = 15


def look(kind: str, title: str) -> tuple[str, int]:
    """The icon and the colour of a message. A sale shows by its sign whether it earned or lost."""
    if kind in TROUBLES:
        return "⚠️", TROUBLE
    if kind == "filled":
        earned = re.search(r"([+-])[\d,]+원", title)
        if earned and earned.group(1) == "-":
            return "📉", DOWN
        return ("💰", UP) if earned else ("🛒", PLAIN)
    return ICONS.get(kind, "🔔"), PLAIN


def parts(text: str) -> tuple[str, list[str], list[str]]:
    """The first line, the lines under it and the small print."""
    title, _, under = text.strip().partition("\n")
    rest = under.strip().split("\n") if under.strip() else []
    return title, [r for r in rest if not r.startswith(FOOT)], [r.removeprefix(FOOT) for r in rest if r.startswith(FOOT)]


def merged(items: list[tuple[str, str]]) -> tuple[str, list[str], list[str]]:
    """Orders, warnings or fills of the same moment as one message: a line for each stock, and what they share said once."""
    split = [parts(text) for _, text in items]
    heads = [title.partition(": ") for title, _, _ in split]
    alike = len({head for head, _, _ in heads}) == 1
    sales = all(kind == "filled" for kind, _ in items)
    title = f"{heads[0][0] if alike else '체결' if sales else '주문'} {len(items)}건"
    rows = []
    for head, _, rest in heads:
        found = re.match(r"^(.+) ([\d,]+주)(?:, (.+))?$", rest)
        name, qty, value = found.groups() if found else (rest, "", None)
        rows.append(f"- {name}: " + ", ".join(x for x in ("" if alike else head, value if sales and value else "", qty, "" if sales or not value else value) if x))
    if sales and alike:
        cells = [re.match(r"^손익: ([+-][\d,]+)원$", line) for _, body, _ in split for line in body]
        earned = [int(c.group(1).replace(",", "")) for c in cells if c]
        if len(earned) == len(items):
            title += f", 합계 {sum(earned):+,}원"
    own = ("주문 가격: ", "주문 금액: ", "수량: ", *(() if not sales else ("손익: ", "수익률: ", "산 돈: ", "산 가격: ", "판 가격: ", "판 돈: ", "손절 가격: ", "가진 수량: ", "이유: ")))
    once = lambda lists: list(dict.fromkeys(line for lines in lists for line in lines if not line.startswith(own)))  # noqa: E731
    return title, rows + once(body for _, body, _ in split), once(foot for _, _, foot in split)


# A cell this short stands beside two others. A longer one takes the whole width.
NARROW = 34
BLANK = "\u200b"


def cells(body: list[str]) -> tuple[str, list[dict]]:
    """The lines of a message as the cells of a card, in their order. Words before the first cell stay a sentence on top."""
    top, fields = [], []
    for line in body:
        found = re.match(r"^(- )?([^:]{1,60}): (.+)$", line)
        if found and not re.search(r"https?$", found.group(2)):
            stock, name, value = found.groups()
            short = len(value) <= NARROW and ". " not in value and name not in ("이유", "다음", "할 일", "참고", "체결", "영향", "서버에서 볼 것")
            fields.append({"name": name, "value": value.replace(", ", "\n") if stock and short else value, "inline": short})
        elif line.strip():
            if not fields:
                top.append(line)
            elif fields[-1]["name"] == BLANK and not fields[-1]["inline"]:
                fields[-1]["value"] += "\n" + line
            else:
                fields.append({"name": BLANK, "value": line, "inline": False})
    placed, run = [], 0
    for field in [*fields, None]:
        # Discord spreads two cells over the row. A third, empty one keeps the columns where they are.
        if (field is None or not field["inline"]) and run % 3 == 2:
            placed.append({"name": BLANK, "value": BLANK, "inline": True})
        if field is None:
            break
        run = run + 1 if field["inline"] else 0
        placed.append({**field, "name": field["name"][:250], "value": field["value"][:1000]})
    return "\n".join(top)[:1900], placed[:25]


def _together(items: list[tuple[str, str]]) -> tuple[str, list[str], list[str]]:
    return merged(items) if len(items) > 1 else parts(items[0][1])


def compose(items: list[tuple[str, str]]) -> dict:
    """The Discord message of one or more (kind, text): the first line, so a phone shows it in its banner, and a card under it."""
    title, body, foot = _together(items)
    icon, color = look(items[0][0], title)
    top, fields = cells(body)
    card = {"color": color, **({"description": top} if top else {}), **({"fields": fields} if fields else {}), **({"footer": {"text": "\n".join(foot)[:1000]}} if foot else {})}
    return {"content": f"{icon} **{title}**"[:1900], "embeds": [card] if len(card) > 1 else [], "allowed_mentions": {"parse": []}}


def plain(items: list[tuple[str, str]]) -> str:
    """The same message for Slack, which has no cards of this kind."""
    title, body, foot = _together(items)
    return "\n".join([f"{look(items[0][0], title)[0]} *{title}*", *body, *(f"_{line}_" for line in foot)])


def post(channel: NotificationChannel, text: str, kind: str = "") -> None:
    post_all(channel, [(kind, text)])


def post_all(channel: NotificationChannel, items: list[tuple[str, str]]) -> None:
    """Sends one message to one channel, or raises NotifyError with a reason that holds no part of the address."""
    url = decrypt_json(channel.url_ciphertext)["url"]
    body = compose(items) if channel.kind == "discord" else {"text": plain(items)[:3000]}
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


def _answered(db: Session, note: Notification, channel: NotificationChannel) -> bool:
    """An order that was sent and taken is one message: `order_sent` gives way where `order_accepted` is told too."""
    if note.kind != "order_sent" or "order_accepted" not in channel.events or not note.dedupe_key:
        return False
    return db.scalar(select(Notification.notification_id).where(Notification.dedupe_key == note.dedupe_key.replace("order_sent:", "order_accepted:", 1))) is not None


def deliver(db: Session, limit: int = 50, *, kind: str | None = None) -> dict[str, int]:
    """Sends the stored notifications, oldest first. A channel that fails keeps the message for the next call.

    Orders that wait together go out as one message, and so do fills and warnings of the same sort."""
    count = {"sent": 0, "failed": 0, "skipped": 0}
    pending = select(Notification).where(Notification.status == "pending")
    if kind is not None:
        pending = pending.where(Notification.kind == kind)
    groups: dict[tuple, list[Notification]] = {}
    for note in db.scalars(pending.order_by(Notification.notification_id).limit(limit).with_for_update(skip_locked=True)).all():
        channels = [c for c in db.scalars(select(NotificationChannel).where(NotificationChannel.user_id == note.user_id, NotificationChannel.enabled).order_by(NotificationChannel.channel_id))
                    if note.kind in c.events and not _answered(db, note, c)]
        if not channels or note.created_at < now() - TOO_OLD:
            note.status = "skipped"
            count["skipped"] += 1
            continue
        head, _, named = note.text.split("\n")[0].partition(": ")
        family = "orders" if note.kind in ORDERS else "filled" if note.kind == "filled" else head if note.kind == "watcher_stalled" and named else note.notification_id
        base = (tuple(channels), family)
        turn = 0
        while len(groups.get((*base, turn), ())) >= TOGETHER:
            turn += 1
        groups.setdefault((*base, turn), []).append(note)
    for (channels, _, _), notes in groups.items():
        errors = []
        for channel in channels:
            try:
                post_all(channel, [(n.kind, n.text) for n in notes])
                channel.last_sent_at, channel.last_error = now(), None
            except NotifyError as error:
                channel.last_error = str(error)
                errors.append(str(error))
        for note in notes:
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
