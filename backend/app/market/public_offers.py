"""Tells investors each morning which public offerings (공모주) to subscribe to and which are listed today.

    ./run.sh python -m app.market.public_offers     # prints today's message, stores and sends nothing

No broker takes a subscription through its API, so the investor subscribes in the app of the broker that handles the
offering. The message names that broker. The schedule comes from the depository through the KIS API. It says nothing
about how many shares the investor got: the line about selling is for whoever got some.
"""
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import notify
from ..auth import now
from ..brokers.base import KST
from ..db import session_factory
from ..models import MarketDay, Notification, NotificationChannel
from . import feed

KIND = "public_offer"
# The collector's rounds in these hours read the schedule until the day's message is stored. Subscriptions start at ten or earlier.
FIRST, LAST = time(8, 0), time(10, 0)
# A listing follows the start of the subscription by a week or two.
BACK = timedelta(days=45)
# The smallest subscription is ten shares for most offerings, and half the price is paid ahead.
SHARES = 10
WEEKDAYS = "월화수목금토일"


def next_open_day(db: Session, day: date) -> date:
    """The next trading day. A day the calendar does not know is open on weekdays."""
    while True:
        day += timedelta(days=1)
        known = db.get(MarketDay, day)
        if known.is_open if known else day.weekday() < 5:
            return day


def written(day: date) -> str:
    return f"{day.month}월 {day.day}일({WEEKDAYS[day.weekday()]})"


def line(offer: dict) -> str:
    price = offer["price_krw"]
    cost = f"공모가 {price:,}원, {SHARES}주 청약하면 증거금 {price * SHARES // 2:,}원" if price else "공모가 미정"
    return f"- {offer['name']}: {', '.join(offer['brokers']) or '증권사 미정'}. {cost}"


def headline(listed: list, closing: list, running: list, coming: list, today: date) -> str:
    """What there is to do today, in one line."""
    said = [f"{word} {len(found)}건" for word, found in (("상장", listed), ("청약 마감", closing), ("청약 중", running), ("다음 거래일 청약", coming)) if found]
    return f"공모주 {written(today)}: " + (", ".join(said) or "확인할 일정이 있습니다")


def message(offers: list[dict], unread: list[str], today: date, following: date) -> str | None:
    """The day's message, or None when there is nothing to do today or on the next trading day."""
    closing = [o for o in offers if o["closes"] == today]
    running = [o for o in offers if o["opens"] <= today < o["closes"]]
    coming = [o for o in offers if today < o["opens"] <= following]
    listed = [o for o in offers if o["listed"] == today]
    parts = []
    if listed:
        parts.append("오늘 상장. 받은 주식을 시작 가격에 팔려면 9시 전에 매도 주문을 넣으세요.\n" + "\n".join(f"- {o['name']}: 공모가 {o['price_krw']:,}원, 청약한 증권사 {', '.join(o['brokers'])}" for o in listed))
    if closing:
        parts.append("오늘 청약 마감\n" + "\n".join(map(line, closing)))
    if running:
        parts.append("청약 중\n" + "\n".join(f"{line(o)}. {written(o['closes'])} 마감" for o in running))
    if coming:
        parts.append("다음 거래일에 청약 시작. 계좌가 없으면 오늘 만드세요.\n" + "\n".join(f"{line(o)}. {written(o['opens'])} 시작" for o in coming))
    if unread:
        parts.append("일정을 읽지 못한 공모주입니다. 증권사 앱에서 확인하세요: " + ", ".join(unread))
    return "\n\n".join([headline(listed, closing, running, coming, today), *parts]) if parts else None


def text_of(db: Session, today: date) -> str | None:
    """The message of a day, from the schedule as it stands now. None when nothing is due or no connected account can read the schedule."""
    quotes = feed.Quotes(db, "public_offers")
    if not quotes:
        return None
    following = next_open_day(db, today)
    offers, unread = quotes.call(lambda api, token: api.public_offers(token, today - BACK, following))
    return message(offers, unread, today, following)


def tell_due(db: Session, moment: datetime) -> dict | None:
    """Stores the day's message for every investor with a channel that asked for it. One a day, however often it runs."""
    local = moment.astimezone(KST)
    if not FIRST <= local.time() < LAST:
        return None
    today = local.date()
    users = {c.user_id for c in db.scalars(select(NotificationChannel).where(NotificationChannel.enabled)) if KIND in c.events}
    keys = {f"{KIND}:{user_id}:{today.isoformat()}": user_id for user_id in sorted(users)}
    for told in db.scalars(select(Notification.dedupe_key).where(Notification.dedupe_key.in_(keys or [""]))):
        del keys[told]
    if not keys:
        return None
    text = text_of(db, today)
    if not text:
        return None
    for key, user_id in keys.items():
        notify.emit(db, user_id, KIND, text, dedupe=key)
    db.commit()
    return {"told": len(keys)}


def main() -> None:
    today = now().astimezone(KST).date()
    with session_factory()() as db:
        print(text_of(db, today) or "nothing today")


if __name__ == "__main__":
    main()
