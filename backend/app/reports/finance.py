"""What a company earned and what it is worth at today's price: DART's annual statement, and the broker's number of shares.

The statement is the newest annual report (사업보고서), consolidated where there is one. The amounts are won, as DART
gives them. Nothing is stored here: a report keeps what it read. A ratio whose base is zero or negative is None, because
a growth from a loss and a price against a loss say nothing.
"""
from datetime import date

from sqlalchemy.orm import Session

from ..brokers import BrokerError
from ..market import disclosures, feed
from ..models import DartCorp

ANNUAL = "11011"
REFUSED = {"020": "service_busy", "010": "key_refused", "011": "key_refused", "012": "key_refused", "901": "key_refused"}
# Each line: the statements it is in, its standard ids, then the names a company may use instead. Net profit and equity are the owners' part.
LINES = {
    "revenue_krw": (("IS", "CIS"), ("ifrs-full_Revenue",), ("매출액", "수익(매출액)", "영업수익", "매출")),
    "operating_krw": (("IS", "CIS"), ("dart_OperatingIncomeLoss",), ("영업이익", "영업이익(손실)", "영업손익")),
    "net_krw": (("IS", "CIS"), ("ifrs-full_ProfitLossAttributableToOwnersOfParent", "ifrs-full_ProfitLoss"), ("당기순이익", "당기순이익(손실)", "당기순손익")),
    "owners_krw": (("BS",), ("ifrs-full_EquityAttributableToOwnersOfParent", "ifrs-full_Equity"), ("자본총계",)),
    "equity_krw": (("BS",), ("ifrs-full_Equity",), ("자본총계",)),
    "debt_krw": (("BS",), ("ifrs-full_Liabilities",), ("부채총계",)),
}


def amount(raw: object) -> int | None:
    """DART writes 333,605 or 333605, -12 for a loss, and nothing or - for no value."""
    try:
        return int(str(raw or "").replace(",", "").strip())
    except ValueError:
        return None


def ratio(part: float | None, whole: float | None) -> float | None:
    """part over whole in percent. None unless the whole is above zero."""
    return None if part is None or whole is None or whole <= 0 else round(part / whole * 100, 1)


def growth(now_: float | None, before: float | None) -> float | None:
    return None if now_ is None or before is None or before <= 0 else round((now_ / before - 1) * 100, 1)


def lines_of(rows: list[dict]) -> dict[str, dict]:
    """The row of each line. The standard id comes before the name."""
    found = {}
    for key, (statements, ids, names) in LINES.items():
        inside = [r for r in rows if r.get("sj_div") in statements]
        row = next((r for wanted in ids for r in inside if r.get("account_id") == wanted), None) \
            or next((r for name in names for r in inside if str(r.get("account_nm", "")).replace(" ", "") == name), None)
        if row:
            found[key] = row
    return found


def statement(key: str, corp_code: str, today: date) -> dict | None:
    """The newest annual statement: last year's, or the one before while last year's is not filed. None when DART has neither. Raises DartError."""
    for year in (today.year - 1, today.year - 2):
        for basis in ("CFS", "OFS"):
            data = disclosures._get("/fnlttSinglAcntAll.json", {"crtfc_key": key, "corp_code": corp_code, "bsns_year": str(year), "reprt_code": ANNUAL, "fs_div": basis}).json()
            status = str(data.get("status", ""))
            if status == "013":
                continue
            if status != "000":
                raise disclosures.DartError(REFUSED.get(status, "service_unavailable"), f"DART {status}")
            rows = data.get("list") or []
            lines = lines_of(rows)
            years = [{"year": year - back, **{name: amount(lines[name].get(field)) if name in lines else None for name in ("revenue_krw", "operating_krw", "net_krw")}}
                     for back, field in ((2, "bfefrmtrm_amount"), (1, "frmtrm_amount"), (0, "thstrm_amount"))]
            this = {name: amount(row.get("thstrm_amount")) for name, row in lines.items()}
            last, before = years[-1], years[-2]
            return {"year": year, "basis": "연결" if basis == "CFS" else "별도", "rcept_no": next((str(r["rcept_no"]) for r in rows if r.get("rcept_no")), None), "years": years,
                    "owners_krw": this.get("owners_krw"), "revenue_growth_pct": growth(last["revenue_krw"], before["revenue_krw"]),
                    "operating_growth_pct": growth(last["operating_krw"], before["operating_krw"]), "margin_pct": ratio(last["operating_krw"], last["revenue_krw"]),
                    "margin_before_pct": ratio(before["operating_krw"], before["revenue_krw"]), "roe_pct": ratio(this.get("net_krw"), this.get("owners_krw")),
                    "debt_ratio_pct": ratio(this.get("debt_krw"), this.get("equity_krw"))}
    return None


def shares_of(db: Session, symbol: str) -> int | None:
    """The number of listed common shares, from a connected account that can tell. None when none can or the broker does not answer."""
    pool = feed.Quotes(db, "listed_shares")
    if not pool:
        return None
    try:
        return pool.call(lambda api, token: api.listed_shares(token, symbol))
    except BrokerError:
        return None


def value_of(found: dict, shares: int | None, close_krw: float | None) -> dict | None:
    """The market value of the common shares at the close, and the close against last year's profit and equity."""
    if not shares or not close_krw:
        return None
    cap = shares * close_krw
    over = lambda base: round(cap / base, 1) if base and base > 0 else None  # noqa: E731
    return {"market_cap_krw": cap, "per": over(found["years"][-1]["net_krw"]), "pbr": over(found["owners_krw"])}


def of(db: Session, key: str | None, symbol: str, close_krw: float | None, today: date) -> tuple[dict | None, list[str]]:
    """The company's statement and value, and what went wrong as warnings. None without a DART key or for a stock DART does not know."""
    corp = db.get(DartCorp, symbol)
    if not key or not corp:
        return None, ["finance"]
    try:
        found = statement(key, corp.corp_code, today)
    except (disclosures.DartError, ValueError) as error:
        return None, ["finance:" + getattr(error, "code", "service_unavailable")]
    if found is None:
        return None, ["finance"]
    value = value_of(found, shares_of(db, symbol), close_krw)
    return {**found, "value": value}, ([] if value else ["value"])
