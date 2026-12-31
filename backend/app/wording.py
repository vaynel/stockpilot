"""What an alert says. The first line alone tells what happened; the lines under it say how much, why and what to do.

Plain words, money first. Under the first line, `이름: 값` is one cell of the card that Discord shows and `- 종목: 값` is one
stock of a grid (see notify.compose). The line `계좌: ` is the small print. The text is stored without markup, because the
alerts screen shows the same text.
"""
import re
from decimal import Decimal

from .models import Account, Order, OrderIntent, TradePlan

FOOT = "계좌: "
# The reasons kept on orders use the terms of the order screens. An alert is read on a phone, so it says them in full.
PLAIN = (
    (re.compile(r"^시간 청산, (\d\d:\d\d) 보유 마감$"), r"당일 매매라 \1에 정리합니다"),
    (re.compile(r"^시간 청산, 보유 (\d+)거래일 마감$"), r"정해 둔 \1거래일이 지나 정리합니다"),
    (re.compile(r"^시간 청산, "), ""),
    (re.compile(r"^손절, 손절선 "), "손절선 "),
    (re.compile(r"^추적 청산, 고점 (.+?) 뒤 보호선 "), r"\1까지 오른 뒤 보호선 "),
    (re.compile(r"^VWAP 위 모멘텀 돌파, 기준 ([\d,]+원)"), r"오늘 평균 거래가 위에서 힘이 붙어 \1 돌파"),
    (re.compile(r", 손절 -[\d.]+%$"), ""),
    (re.compile(r"평단 대비 "), "산 가격보다 "),
    (re.compile(r"평단"), "산 가격"),
    (re.compile(r"아래로 내려옴"), "아래로 내려갔습니다"),
)
# service: (what failed, what it means for the investor)
JOBS = {
    "collect": ("계좌와 체결 가져오기", "잔고와 체결이 늦게 보일 수 있습니다. 5분 뒤 다시 시도합니다."),
    "widefill": ("전 종목 시세 채우기", "오늘 시세 일부가 빠질 수 있습니다."),
    "market-daily": ("장 마감 뒤 시세 모으기", "오늘 일봉과 테마가 빠질 수 있습니다."),
    "backup": ("DB 백업", "오늘 백업이 없습니다."),
    "verify-backup": ("백업 확인", "백업을 되살릴 수 있는지 확인하지 못했습니다."),
    "reports": ("리포트 만들기", "새 리포트가 나오지 않았습니다."),
    "api": ("웹 서버", "화면이 열리지 않을 수 있습니다."),
    "trader": ("자동매매 감시", "손절과 매도가 돌지 않을 수 있습니다. 가진 종목을 증권사 앱에서 확인하세요."),
    "daytrader": ("실시간 단타", "새 단타 매수가 멈춥니다. 가진 종목의 매도는 감시 프로세스가 맡습니다."),
    "daily-check": ("하루 점검", "오늘 자료가 온전한지 확인하지 못했습니다."),
    "docmost-sync": ("위키 문서 올리기", "위키의 문서가 옛 내용일 수 있습니다."),
    "alpha-hunt": ("알파 탐색", "연구 작업이 멈췄습니다. 매매에는 영향이 없습니다."),
    "paper": ("모의 기록", "오늘 모의 기록이 빠질 수 있습니다. 실제 돈에는 영향이 없습니다."),
    "closing": ("마감 호가 기록", "오늘 마감 직전의 ETF 값이 빠질 수 있습니다. 매매에는 영향이 없습니다."),
    "forward": ("단타 시험 기록", "오늘의 시험 기록이 빠질 수 있습니다. 다음 거래일에 다시 채웁니다. 매매에는 영향이 없습니다."),
}


def won(value) -> str:
    return f"{int(round(value)):,}원"


def gain(value, base) -> str:
    return f"{int(round(value)):+,}원 ({value / base * 100:+.2f}%)"


def split(why: str | None) -> tuple[str, str]:
    """The reason in plain words, and the strategy named in the brackets at its end."""
    found = re.match(r"^(.*) \(([^()]+)\)$", why or "", re.S)
    said, strategy = found.groups() if found else (why or "", "")
    for old, new in PLAIN:
        said = old.sub(new, said)
    return said, strategy


def foot(account: Account, strategy: str = "") -> str:
    return FOOT + account.account_alias + (f", 전략: {strategy}" if strategy else "")


def _lines(*lines: str) -> str:
    return "\n".join(line for line in lines if line)


def _named(plan: TradePlan) -> str:
    return plan.name or plan.symbol


def side(intent: OrderIntent) -> str:
    return "매수" if intent.purpose == "entry" else "매도"


def order(intent: OrderIntent, plan: TradePlan, account: Account, *, accepted: bool, again: bool = False, at_close: bool = False) -> str:
    said, strategy = split(intent.why)
    return _lines(
        f"{'다시 ' if again else ''}{side(intent)} 주문: {_named(plan)} {intent.qty}주, {won(intent.limit_price_krw)}",
        f"주문 가격: {won(intent.limit_price_krw)}",
        f"수량: {intent.qty}주",
        f"주문 금액: {won(intent.limit_price_krw * intent.qty)}",
        "이유: " + ("앞 주문이 체결되지 않아 새로 냈습니다. 또 안 되면 알리지 않고 다시 냅니다" if again else said),
        "" if accepted else "상태: 증권사의 답을 기다리는 중",
        "체결: 15:30에 한꺼번에 됩니다" if at_close else "",
        foot(account, strategy),
    )


def refused(intent: OrderIntent, plan: TradePlan, account: Account, detail: str) -> str:
    return _lines(
        f"{side(intent)} 주문 거절: {_named(plan)} {intent.qty}주",
        f"증권사 답: {detail}",
        "다음: 이 종목은 사지 않고 넘어갑니다." if intent.purpose == "entry" else "다음: 주식은 아직 가지고 있습니다. 팔 조건이 이어지면 1분 뒤 다시 시도합니다. 급하면 증권사 앱에서 파세요.",
        foot(account),
    )


def doubtful(intent: OrderIntent, plan: TradePlan, account: Account) -> str:
    return _lines(
        f"{side(intent)} 주문이 들어갔는지 확인 중: {_named(plan)} {intent.qty}주",
        "증권사의 답을 받지 못했습니다. 두 번 나가지 않도록 증권사의 주문 목록과 먼저 대조합니다.",
        foot(account),
    )


def cancelled(intent: OrderIntent, plan: TradePlan, account: Account, order: Order) -> str:
    return _lines(
        f"{side(intent)} 주문 취소: {_named(plan)} {order.order_qty - order.filled_qty}주",
        f"그 전에 {order.filled_qty}주는 체결됐습니다." if order.filled_qty else "체결된 주식은 없습니다.",
        foot(account),
    )


def filled(intent: OrderIntent, order: Order, plan: TradePlan, account: Account, qty: int, amount: Decimal) -> str:
    """What a fill did and, for a sale, what it earned against the plan's average price.

    Called after the fill is counted into the plan. Fees and taxes are not known yet: the broker reports them later."""
    price, avg = amount / qty, plan.avg_entry_krw or Decimal(0)
    left = max(order.order_qty - order.filled_qty, 0)
    said, strategy = split(intent.why)
    part = "일부 " if left else ""
    waiting = f"체결된 수량: {order.order_qty}주 가운데 {order.filled_qty}주" if left else ""
    why = f"이유: {said}" if said else ""
    if intent.purpose == "entry":
        guarded = plan.stop_pct and plan.stop_pct > 0 and avg
        return _lines(
            f"{part}샀습니다: {_named(plan)} {qty}주, {won(amount)}",
            f"산 돈: {won(amount)}", f"산 가격: {won(price)}", f"수량: {qty}주",
            f"손절 가격: {won(int(avg * (100 - plan.stop_pct) / 100))}" if guarded else "손절 가격: –",
            f"가진 수량: {plan.held_qty}주", waiting, why, foot(account, strategy))
    earned = gain((price - avg) * qty, avg * qty) if avg else ""
    total = plan.sold_krw - plan.bought_krw if plan.held_qty == 0 and plan.bought_krw else None
    return _lines(
        f"{part}팔았습니다: {_named(plan)} {qty}주{', ' + earned if earned else ''}",
        # The same six cells in the same places on every card.
        f"손익: {earned.split(' (')[0] or '–'}", f"수익률: {earned.partition('(')[2].rstrip(')') or '–'}", f"수량: {qty}주",
        f"산 가격: {won(avg) if avg else '–'}", f"판 가격: {won(price)}", f"판 돈: {won(amount)}",
        waiting,
        # Said only when the plan was sold in pieces: otherwise it repeats the first cells.
        f"나눠 판 것 모두: {gain(total, plan.bought_krw)}" if total is not None and abs(total - (price - avg) * qty) >= 1 else "",
        f"남은 수량: {plan.held_qty}주" if plan.held_qty else "",
        why,
        foot(account, strategy) + ". 수수료와 세금을 빼기 전입니다.",
    )


def stopped(account: Account, said: str) -> str:
    return _lines(f"새 매수를 멈췄습니다: {said}", "가진 주식의 매도는 계속합니다. 전략 배정 화면에서 까닭을 보고 다시 켤 수 있습니다.", foot(account))


def unguarded(plan: TradePlan, account: Account, title: str, todo: str) -> str:
    return _lines(f"{title}: {_named(plan)} {plan.held_qty}주", f"할 일: {todo}", foot(account))


def stalled(last: str) -> str:
    return _lines("자동 매도가 멈췄습니다", f"마지막으로 돈 때: {last}", "할 일: 가진 주식이 손절선 아래로 내려가도 팔지 않습니다. 증권사 앱에서 직접 확인하세요.", "서버에서 볼 것: stockpilot-trader 서비스")


def job(unit: str) -> str:
    key = unit.removeprefix("stockpilot-").removesuffix(".service")
    name, effect = JOBS.get(key, (unit, ""))
    return _lines(f"서버 작업 실패: {name}", f"영향: {effect}" if effect else "", f"서버에서 볼 것: journalctl -u {unit}")
