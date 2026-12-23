"""The investor's own records: the daily journal, watch groups, and the history of one holding."""
import html
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from .. import holding_prices, paper_stop, sync
from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..brokers import BrokerError
from ..market import bars, feed
from ..market.watch_trends import watch_trends
from ..models import Account, Fill, JournalDay, JournalReview, PaperStopRatio, PositionDaily, RealizedMatch, Stock, User, WatchGroup, WatchItem
from .accounts import owned
from .history import day_start, fill_row, intents_by_order, realized_by_order, user_accounts

router = APIRouter()
WATCH_LIMIT = 100
# A day is looked back on a few times. The limit keeps one day's answer small.
REVIEW_LIMIT = 20
# Field names of the imported notes per trade, in the investor's words.
LEGACY_LABELS = {"buy_point": "매수 시점", "sell_point": "매도 시점", "buy_reason": "매수 이유", "sell_reason": "매도 이유", "memo": "메모", "lesson": "배운 점"}


def plain(text: str) -> str:
    """Imported memos are HTML from a rich-text editor. The journal here is plain text with line breaks."""
    if "<" not in text:
        return text
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(re.sub(r"<[^>]+>", "", text))).strip()


class JournalInput(BaseModel):
    memo: str = Field(default="", max_length=20000)
    next_action: str = Field(default="", max_length=500)
    # Notes per stock traded that day, by symbol.
    stock_notes: dict[str, str] = Field(default_factory=dict)
    status: Literal["draft", "saved"]


def journal_body(db: Session, user: User, day: date, journal: JournalDay | None) -> dict:
    accounts = user_accounts(db, user, [])
    alias = {a.account_id: a.account_alias for a in accounts}
    ids = list(alias) or [0]
    window = (day_start(day), day_start(day + timedelta(days=1)))
    fills = db.scalars(select(Fill).where(Fill.account_id.in_(ids), Fill.executed_at >= window[0], Fill.executed_at < window[1]).order_by(Fill.executed_at.desc(), Fill.fill_id.desc())).all()
    pnl, sells = db.execute(select(func.sum(RealizedMatch.net_pnl_krw), func.count()).where(RealizedMatch.account_id.in_(ids), RealizedMatch.exit_at >= window[0], RealizedMatch.exit_at < window[1])).one()
    content = journal.content if journal else {}
    legacy = content.get("per_stock") or {}
    names = dict(db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_([key.split("#")[0] for key in legacy] or [""]))).all())
    realized = realized_by_order(db, [f.order_id for f in fills if f.order_id and f.side == "sell"])
    intents = intents_by_order(db, [f.order_id for f in fills if f.order_id])
    return {
        "date": day, "status": journal.status if journal else "none", "updated_at": journal.updated_at if journal else None,
        "memo": plain(str(content.get("memo") or "")), "next_action": str(content.get("next_action") or ""),
        "stock_notes": {k: str(v) for k, v in (content.get("stock_notes") or {}).items()},
        # Notes per trade from the imported journal, shown as they were and not edited here.
        "legacy_notes": [{"symbol": key.split("#")[0], "name": names.get(key.split("#")[0], key.split("#")[0]), "text": ", ".join(f"{LEGACY_LABELS.get(k, k)}: {v}" for k, v in value.items() if v)}
                         for key, value in legacy.items() if isinstance(value, dict)],
        "fills": [fill_row(f, alias, realized, intents) for f in fills],
        "realized_pnl_krw": pnl, "sell_count": sells,
        # What was learned later, oldest first. Each has its own time. `updated_at` above is the time of the journal itself.
        "reviews": [review_body(r) for r in journal.reviews] if journal else [],
    }


def review_body(review: JournalReview) -> dict:
    return {"review_id": str(review.review_id), "created_at": review.created_at, "text": review.text}


@router.get("/journal/days/{day}")
def read_journal(day: date, user: User = Depends(current_user), db: Session = Depends(get_db)):
    journal = db.scalar(select(JournalDay).where(JournalDay.user_id == user.user_id, JournalDay.trade_date == day))
    return journal_body(db, user, day, journal)


class ChartBar(BaseModel):
    time: str = Field(description="분봉이 시작한 시각 (`HH:MM`)")
    open: float
    high: float
    low: float
    close: float
    volume: float


class ChartFill(BaseModel):
    time: str = Field(description="체결 시각 (`HH:MM`, 한국 시간)")
    side: str = Field(description="`buy` 또는 `sell`")
    qty: int
    price_krw: float = Field(description="체결가")
    account_alias: str


class TradeFill(ChartFill):
    date: date


class TradeClose(BaseModel):
    date: date
    close: float


class WholeTrade(BaseModel):
    fills: list[TradeFill] = Field(description="그날 사거나 판 매매의 모든 체결. 다른 날의 매수와 매도도 들어 있다. 시간순이다.")
    closes: list[TradeClose] = Field(description="첫 체결 14일 전부터 마지막 체결 7일 뒤까지의 일별 종가. 저장된 일봉이 없으면 비어 있다.")
    open: bool = Field(description="아직 다 팔지 않은 매매가 있는지")
    unbought: bool = Field(description="산 기록보다 많이 판 매매가 있는지. 계좌를 연결하기 전에 산 주식이 그렇다.")


class TradeProfit(BaseModel):
    total_krw: float | None = Field(description="번 돈(원). 판 것의 손익에 아직 보유한 주식의 평가손익을 더한다. 모르는 부분이 있으면 `null`이다.")
    return_pct: float | None = Field(description="산 금액에 대한 `total_krw`의 비율(%)")
    realized_krw: float | None = Field(description="판 것의 손익(원). 판 것이 없거나 모르면 `null`이다.")
    valuation_krw: float | None = Field(description="아직 보유한 주식의 평가손익(원). 보유하지 않으면 `null`이다.")
    after_costs: bool = Field(description="`realized_krw`에서 수수료와 세금을 뺐는지. 증권사의 손익 기록이 아직 없으면 체결 금액의 차이라서 `false`다.")
    left_out_qty: int = Field(description="얼마를 벌었는지 기록이 없어 뺀 매도 수량. 계좌를 연결하기 전에 산 주식이 그렇다.")


class DayChart(BaseModel):
    date: date
    symbol: str
    name: str
    source: str | None = Field(description="분봉을 읽은 곳. `stored`는 저장된 분봉, `broker`는 증권사에서 지금 읽은 것, `null`은 분봉이 없는 것이다.")
    bars: list[ChartBar]
    fills: list[ChartFill] = Field(description="그날 이 종목의 체결. 시간순이다.")
    trade: WholeTrade | None = Field(description="그날 사거나 판 매매의 전체. 산 것부터 다 판 것까지 그날 안에 끝났으면 `null`이다.")
    profit: TradeProfit | None = Field(description="그날 사거나 판 매매가 지금까지 번 돈. 그날 체결이 없으면 `null`이다.")


@router.get("/journal/days/{day}/chart", response_model=DayChart)
def journal_chart(day: date, symbol: str = Query(min_length=1, max_length=12), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The minute bars of one stock on one day, with the investor's own fills laid on them."""
    accounts = user_accounts(db, user, [])
    alias = {a.account_id: a.account_alias for a in accounts}
    window = (day_start(day), day_start(day + timedelta(days=1)))
    every = holding_prices.fills_of(db, symbol, list(alias) or [0])
    fills = [f for f in every if window[0] <= f.executed_at < window[1]]
    whole, still_held, unbought = holding_prices.trades_of(every, day)
    stock = db.get(Stock, symbol)
    name = stock.name if stock else next((f.name for f in fills if f.name), symbol)
    rows, source = [], None
    try:
        days = [d for d in bars.load(symbol, day, day) if d.day == day]
    except Exception:  # noqa: BLE001  without the store of bars the broker is asked
        days = []
    if days:
        one = days[0]
        rows = [{"time": bars.clock_of(slot), "open": one.open[slot], "high": one.high[slot], "low": one.low[slot], "close": one.close[slot], "volume": one.volume[slot]} for slot in range(bars.SLOTS) if one.traded()[slot]]
        source = "stored"
    else:
        # A stock outside the watch groups has no stored bars on the day it was traded. The broker keeps about a year.
        try:
            pool = feed.Quotes(db, "minute_bars")
            read = pool.call(lambda api, token: feed.day_of(api, token, symbol, day)) if pool else []
        except BrokerError:
            read = []
        if read:
            rows = [{"time": clock[:2] + ":" + clock[2:], "open": o, "high": h, "low": low, "close": c, "volume": v} for _, clock, o, h, low, c, v in read if "0900" <= clock <= "1530"]
            source = "broker"
            try:
                feed.store({symbol: read})
            except Exception:  # noqa: BLE001  the chart is shown either way; the next visit asks the broker again
                pass

    def mark(f: Fill) -> dict:
        at = f.executed_at.astimezone(KST)
        return {"date": at.date(), "time": at.strftime("%H:%M"), "side": f.side, "qty": f.qty, "price_krw": f.price_krw, "account_alias": alias.get(f.account_id, "")}

    trade = None
    if whole and (len(whole) > len(fills) or still_held or unbought):
        # Some days on each side, so that a stock held for one night still shows where its price came from and went.
        first, last = mark(whole[0])["date"] - timedelta(days=14), mark(whole[-1])["date"] + timedelta(days=7)
        trade = {"fills": [mark(f) for f in whole], "open": still_held, "unbought": unbought,
                 "closes": [{"date": d, "close": close} for d, close in holding_prices.closes(db, symbol, first, last)]}
    trades = holding_prices.split_trades(every)
    mine = [t for t in trades if any(holding_prices.day_of(f) == day for f in t[0])]
    holders = {t[0][0].account_id for t in mine if t[1]}
    profit = holding_prices.profit_of(db, symbol, mine, trades, [a for a in accounts if a.account_id in holders]) if mine else None
    return {"date": day, "symbol": symbol, "name": name, "source": source, "bars": rows, "fills": [mark(f) for f in fills], "trade": trade, "profit": profit}


@router.put("/journal/days/{day}")
def write_journal(day: date, body: JournalInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if day > now().astimezone(KST).date():
        raise ApiError(422, "future_date", "day")
    notes = {symbol.strip(): text.strip() for symbol, text in body.stock_notes.items() if text.strip()}
    if any(len(symbol) > 12 or len(text) > 5000 for symbol, text in notes.items()) or len(notes) > 200:
        raise ApiError(422, "invalid_input", "stock_notes")
    memo, action = body.memo.strip(), body.next_action.strip()
    if body.status == "saved" and not (memo or action or notes):
        raise ApiError(422, "journal_empty", "memo")
    journal = db.scalar(select(JournalDay).where(JournalDay.user_id == user.user_id, JournalDay.trade_date == day))
    if journal and journal.reviews:
        # A review was written about this text. Rewriting it now would leave the review speaking of something else.
        raise ApiError(409, "journal_reviewed", "memo")
    if not journal:
        journal = JournalDay(user_id=user.user_id, trade_date=day, content={}, status=body.status)
        db.add(journal)
    # Keys this screen does not edit, such as the imported notes per trade, stay as they are.
    journal.content = {**journal.content, "memo": memo, "next_action": action, "stock_notes": notes, "format": "text"}
    journal.status = body.status
    journal.updated_at = now()
    db.commit()
    return journal_body(db, user, day, journal)


@router.delete("/journal/days/{day}", status_code=204)
def delete_journal(day: date, user: User = Depends(current_user), db: Session = Depends(get_db)):
    journal = db.scalar(select(JournalDay).where(JournalDay.user_id == user.user_id, JournalDay.trade_date == day))
    if journal:
        db.delete(journal)
        db.commit()


class ReviewInput(BaseModel):
    text: str = Field(min_length=1, max_length=5000, description="결과를 확인한 뒤에 배운 점", examples=["손절선을 지킨 것은 맞았다. 다음 날 반등했지만 규칙대로 판 것이다."])


class JournalReviewRecord(BaseModel):
    review_id: str
    created_at: datetime = Field(description="복기를 쓴 시각. 일지를 쓴 시각(`updated_at`)과 따로 남는다.")
    text: str


def saved_journal(db: Session, user: User, day: date) -> JournalDay:
    journal = db.scalar(select(JournalDay).where(JournalDay.user_id == user.user_id, JournalDay.trade_date == day))
    if not journal:
        raise ApiError(404, "journal_not_found", "day")
    return journal


@router.post("/journal/days/{day}/reviews", status_code=201, response_model=JournalReviewRecord)
def add_review(day: date, body: ReviewInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Adds what was learned later to the journal of a day. The journal itself is not changed."""
    journal = saved_journal(db, user, day)
    text = body.text.strip()
    if not text:
        raise ApiError(422, "review_empty", "text")
    if journal.status != "saved":
        # A draft is still being written. There is no first judgement to keep yet.
        raise ApiError(409, "journal_not_saved", "day")
    if len(journal.reviews) >= REVIEW_LIMIT:
        raise ApiError(409, "too_many_reviews", "text")
    review = JournalReview(journal_id=journal.journal_id, text=text, created_at=now())
    journal.reviews.append(review)
    db.commit()
    return review_body(review)


@router.delete("/journal/days/{day}/reviews/{review_id}", status_code=204)
def delete_review(day: date, review_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Removes one review. The journal of the day stays as it was first written."""
    journal = saved_journal(db, user, day)
    review = next((r for r in journal.reviews if str(r.review_id) == review_id), None)
    if not review:
        raise ApiError(404, "review_not_found", "review_id")
    journal.reviews.remove(review)
    db.commit()


@router.get("/stocks")
def search_stocks(q: str = Query(min_length=1, max_length=40), limit: int = Query(default=20, ge=1, le=50), _: User = Depends(current_user), db: Session = Depends(get_db)):
    term = q.strip()
    found = db.scalars(select(Stock).where(or_(Stock.name.ilike(f"%{term}%"), Stock.symbol.ilike(f"{term}%"))).order_by(Stock.name.ilike(f"{term}%").desc(), Stock.name).limit(limit)).all()
    return {"stocks": [{"symbol": s.symbol, "name": s.name, "market": s.market, "trading_status": s.trading_status} for s in found]}


class GroupInput(BaseModel):
    name: str = Field(min_length=1, max_length=20)


class ItemsInput(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=WATCH_LIMIT)


def held_symbols(db: Session, user: User) -> dict[str, Decimal]:
    """Symbols in the latest balance of any connected account, with their price."""
    from .accounts import portfolio

    accounts = [str(a.account_id) for a in user_accounts(db, user, []) if a.credential]
    return {p["symbol"]: p["price_krw"] for p in portfolio(account_ids=accounts, user=user, db=db)["positions"]} if accounts else {}


def group_body(group: WatchGroup, held: dict[str, Decimal], closes: dict[str, tuple[float, str]] | None = None, trends: dict | None = None) -> dict:
    """A held stock shows the price of the balance. Any other shows the close of its newest collected minute bar, with the time of that bar."""
    db = object_session(group)
    states = sync.stock_states(db, [i.symbol for i in group.items])
    # An item stored without a name, such as the ETF groups made outside the screens, takes the name of the stock list.
    missing = [i.symbol for i in group.items if not i.name]
    names = dict(db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_(missing))).all()) if missing else {}
    closes = closes or {}
    trends = trends or {}
    return {"group_id": str(group.group_id), "name": group.name,
            "items": [{"symbol": i.symbol, "name": i.name or names.get(i.symbol) or i.symbol, "memo": i.memo, "registered_price_krw": i.registered_price_krw, "added_at": i.added_at,
                       "trend": trends.get(i.symbol), "held": i.symbol in held, "price_krw": held.get(i.symbol) or (closes[i.symbol][0] if i.symbol in closes else None),
                       "price_at": None if i.symbol in held or i.symbol not in closes else closes[i.symbol][1], **states[i.symbol]}
                      for i in sorted(group.items, key=lambda i: (i.sort_order, i.added_at))]}


def watch_market_data(db: Session, symbols: set[str]):
    today = now().astimezone(KST).date()
    closes = bars.last_closes(sorted(symbols), today)
    return closes, watch_trends(db, symbols, closes, today)


def own_group(db: Session, user: User, group_id: str) -> WatchGroup:
    group = db.get(WatchGroup, int(group_id)) if group_id.isdigit() else None
    if not group or group.user_id != user.user_id:
        raise ApiError(404, "group_not_found", "group_id")
    return group


@router.get("/watch-groups")
def list_groups(user: User = Depends(current_user), db: Session = Depends(get_db)):
    groups = db.scalars(select(WatchGroup).where(WatchGroup.user_id == user.user_id).order_by(WatchGroup.sort_order, WatchGroup.group_id)).all()
    held = held_symbols(db, user)
    closes, trends = watch_market_data(db, {i.symbol for g in groups for i in g.items})
    return {"groups": [group_body(g, held, closes, trends) for g in groups], "limit": WATCH_LIMIT}


@router.post("/watch-groups", status_code=201)
def add_group(body: GroupInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    name = body.name.strip()
    if not name:
        raise ApiError(422, "invalid_input", "name")
    last = db.scalar(select(func.max(WatchGroup.sort_order)).where(WatchGroup.user_id == user.user_id))
    group = WatchGroup(user_id=user.user_id, name=name, sort_order=(last or 0) + 1)
    db.add(group)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "group_name_taken", "name") from None
    return group_body(group, {})


@router.delete("/watch-groups/{group_id}", status_code=204)
def remove_group(group_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own_group(db, user, group_id))
    db.commit()


@router.post("/watch-groups/{group_id}/items")
def add_items(group_id: str, body: ItemsInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    group = own_group(db, user, group_id)
    have = {i.symbol for i in group.items}
    wanted = [s for s in dict.fromkeys(body.symbols) if s not in have]
    if len(have) + len(wanted) > WATCH_LIMIT:
        raise ApiError(422, "group_full", "symbols")
    stocks = {s.symbol: s for s in db.scalars(select(Stock).where(Stock.symbol.in_(wanted or [""])))}
    if len(stocks) != len(wanted):
        raise ApiError(422, "unknown_symbol", "symbols")
    held = held_symbols(db, user)
    order = max((i.sort_order for i in group.items), default=0)
    closes, trends = watch_market_data(db, have | set(wanted))
    for n, symbol in enumerate(wanted, 1):
        # The price on the day it was added, from the balance or the newest bar, to see how the stock moved since.
        price = held.get(symbol) or (closes[symbol][0] if symbol in closes else None)
        group.items.append(WatchItem(symbol=symbol, name=stocks[symbol].name, sort_order=order + n, registered_price_krw=price))
    db.commit()
    return group_body(group, held, closes, trends)


@router.delete("/watch-groups/{group_id}/items/{symbol}")
def remove_item(group_id: str, symbol: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    group = own_group(db, user, group_id)
    group.items[:] = [i for i in group.items if i.symbol != symbol]
    db.commit()
    held = held_symbols(db, user)
    return group_body(group, held, *watch_market_data(db, {i.symbol for i in group.items}))


@router.get("/positions/{symbol}/history")
def position_history(symbol: str, account_ids: list[str] = Query(default=[]), start: date | None = None, end: date | None = None,
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    """One stock at the end of each day, added up over the chosen accounts. With no account_ids, every account."""
    accounts = [owned(db, user, a) for a in account_ids] if account_ids else user_accounts(db, user, [])
    ids = [a.account_id for a in accounts] or [0]
    where = [PositionDaily.account_id.in_(ids), PositionDaily.symbol == symbol]
    if start:
        where.append(PositionDaily.trade_date >= start)
    if end:
        where.append(PositionDaily.trade_date <= end)
    rows = db.execute(select(PositionDaily.trade_date, func.sum(PositionDaily.position_qty), func.sum(PositionDaily.value_krw), func.sum(PositionDaily.valuation_pnl_krw),
                             func.max(PositionDaily.close_price_krw), func.max(PositionDaily.name)).where(*where).group_by(PositionDaily.trade_date).order_by(PositionDaily.trade_date)).all()
    first, last = db.execute(select(func.min(PositionDaily.trade_date), func.max(PositionDaily.trade_date)).where(PositionDaily.account_id.in_(ids), PositionDaily.symbol == symbol)).one()
    stock = db.get(Stock, symbol)
    return {**holding_prices.annotations(db, symbol, accounts, start, end, first, rows), "symbol": symbol, "name": (stock.name if stock else None) or (rows[-1][5] if rows else symbol), "market": stock.market if stock else None, **sync.stock_states(db, [symbol])[symbol], "first_date": first, "last_date": last,
            "days": [{"date": d, "position_qty": qty, "value_krw": value, "valuation_pnl_krw": pnl, "close_price_krw": price} for d, qty, value, pnl, price, _ in rows]}


@router.get("/positions/{symbol}/paper-stop", response_model=paper_stop.PaperStops)
def position_paper_stop(symbol: str, account_ids: list[str] = Query(default=[]),
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    accounts = [owned(db, user, a) for a in account_ids] if account_ids else user_accounts(db, user, [])
    return paper_stop.report(db, [a for a in accounts if a.environment == "real"], symbol, now())


class PaperRatioInput(BaseModel):
    account_id: str = Field(pattern=r"^[0-9]{1,18}$", description="설정할 계좌 ID")
    sell_pct: int = Field(strict=True, ge=1, le=100, description="신호 당시 모의 보유 수량 중 매도할 비율 (%)")


@router.put("/positions/{symbol}/paper-stop/ratio", response_model=PaperRatioInput)
def set_paper_ratio(symbol: str, body: PaperRatioInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = owned(db, user, body.account_id)
    if account.environment != "real":
        raise ApiError(422, "invalid_input", "account_id")
    if not re.fullmatch(r"[A-Z0-9]{6}", symbol):
        raise ApiError(422, "invalid_input", "symbol")
    db.execute(select(Account.account_id).where(Account.account_id == account.account_id).with_for_update())
    latest = db.scalar(select(PaperStopRatio).where(PaperStopRatio.account_id == account.account_id,
        PaperStopRatio.symbol == symbol).order_by(PaperStopRatio.effective_at.desc()).limit(1))
    if body.sell_pct != (latest.sell_pct if latest else 100):
        at = now()
        if latest and at <= latest.effective_at:
            at = latest.effective_at + timedelta(microseconds=1)
        db.add(PaperStopRatio(account_id=account.account_id, symbol=symbol, sell_pct=body.sell_pct, effective_at=at))
    db.commit()
    return body
