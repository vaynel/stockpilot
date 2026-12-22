"""Kiwoom REST API: token, account number, balance and orders.

Fields follow the Kiwoom REST API document (au10001, ka00001, kt00001, kt00018, kt10000, kt10001, kt10003).
Orders leave only while the setting kiwoom_orders_enabled is true. It is off unless the server is told otherwise.
A Kiwoom app key belongs to one account, so the key itself tells which account it is.
"""
import time
from datetime import date, datetime

import httpx

from ..config import settings
from . import latency, pacing
from .base import BrokerCashFlow, KST, TIMEOUT, Balance, BrokerError, BrokerOrder, BrokerRealized, OrderReceipt, Position, StockInfo, Token, digits, number

HOSTS = {"real": "https://api.kiwoom.com", "paper": "https://mockapi.kiwoom.com"}
MAX_PAGES = 20


class Kiwoom:
    name = "kiwoom"

    def __init__(self, environment: str, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(base_url=HOSTS[environment], timeout=TIMEOUT, transport=transport)
        self.environment = environment
        self.before_order = None

    # Kiwoom allows five queries a second per token. Calls are spaced out, and a refused call waits and tries again.
    PAUSE = 0.25
    # Since 2026-12-09 the quote and chart queries of domestic stocks are cut to three a second until further notice.
    # The notice names the categories only, so every market data path keeps the wider gap. Orders and accounts do not.
    MARKET_PAUSE = 0.36
    MARKET_PATHS = ("/api/dostk/chart", "/api/dostk/mrkcond", "/api/dostk/stkinfo", "/api/dostk/thme")
    RETRIES = 3

    def _post(self, path: str, body: dict, headers: dict | None = None) -> httpx.Response:
        for attempt in range(self.RETRIES):
            scope = (headers or {}).get("authorization", "auth")
            pacing.wait_turn(f"kiwoom:{self.environment}:{scope}", max(self.PAUSE, self.MARKET_PAUSE) if path in self.MARKET_PATHS else self.PAUSE)
            try:
                response = self.http.post(path, json=body, headers={"content-type": "application/json;charset=UTF-8", **(headers or {})})
            except httpx.HTTPError as error:
                raise BrokerError("broker_unavailable", type(error).__name__, retryable=True) from None
            if response.status_code != 429 or attempt == self.RETRIES - 1:
                break
            time.sleep(self.PAUSE * 4 * (attempt + 1))
        if response.status_code in (401, 403):
            raise BrokerError("broker_auth_failed", f"HTTP {response.status_code}")
        if response.status_code >= 500 or response.status_code == 429:
            raise BrokerError("broker_unavailable", f"HTTP {response.status_code}", retryable=True)
        try:
            data = response.json()
        except ValueError:
            raise BrokerError("broker_response_invalid", f"HTTP {response.status_code}, not JSON") from None
        if response.status_code >= 400 or data.get("return_code") not in (0, "0", None):
            message = str(data.get("return_msg", ""))
            # Kiwoom answers a bad key or token with return_code 3 and a message that names the token or the key.
            auth = any(word in message for word in ("토큰", "인증", "appkey", "secretkey", "8005", "8001", "8002", "8030", "8031"))
            raise BrokerError("broker_auth_failed" if auth else "broker_unavailable", message[:200], retryable=not auth)
        return response

    def issue_token(self, app_key: str, app_secret: str) -> Token:
        data = self._post("/oauth2/token", {"grant_type": "client_credentials", "appkey": app_key, "secretkey": app_secret}).json()
        if not data.get("token") or not data.get("expires_dt"):
            raise BrokerError("broker_auth_failed", str(data.get("return_msg", "no token"))[:200])
        expires = datetime.strptime(data["expires_dt"], "%Y%m%d%H%M%S").replace(tzinfo=KST)
        return Token(data["token"], expires)

    def _call(self, token: str, api_id: str, body: dict, path: str = "/api/dostk/acnt", more=None) -> list[dict]:
        """One TR, following cont-yn until the last page. `more(page)` may say after a page that no older page is wanted."""
        pages: list[dict] = []
        headers = {"authorization": "Bearer " + token, "api-id": api_id}
        for _ in range(MAX_PAGES):
            response = self._post(path, body, headers)
            pages.append(response.json())
            if response.headers.get("cont-yn") != "Y" or (more and not more(pages[-1])):
                break
            headers = {**headers, "cont-yn": "Y", "next-key": response.headers.get("next-key", "")}
        return pages

    @staticmethod
    def _symbol(code: object) -> str:
        # "A005930": one letter for the kind of security, then the six-character code.
        text = str(code or "").strip()
        return text[1:] if len(text) == 7 and text[0].isalpha() else text

    def use(self, secret: dict) -> None:
        """Kiwoom needs nothing but the token on a quote call. Here so that every broker can be prepared the same way."""

    @staticmethod
    def _price(raw: object) -> float:
        """A quoted number without its sign: the sign says up or down from the day before. An empty one is 0."""
        text = str(raw or "").strip().replace(",", "").lstrip("+-")
        try:
            return float(text) if text else 0.0
        except ValueError:
            raise BrokerError("broker_response_invalid", "a quote is not a number") from None

    @classmethod
    def _bars(cls, page: dict, day: str) -> list[tuple]:
        """(YYYYMMDD, HHMM, open, high, low, close, volume) of one day."""
        found = []
        for row in page.get("stk_min_pole_chart_qry") or []:
            stamp = str(row.get("cntr_tm", "")).strip()
            close = cls._price(row.get("cur_prc"))
            if len(stamp) < 12 or stamp[:8] != day or close <= 0:
                continue
            found.append((day, stamp[8:12], cls._price(row.get("open_pric")) or close, cls._price(row.get("high_pric")) or close, cls._price(row.get("low_pric")) or close, close, int(cls._price(row.get("trde_qty")))))
        return found

    def _minutes(self, token: str, symbol: str, day: date, pages: int) -> list[tuple]:
        """One-minute bars of a day, newest first from the broker, oldest first here. ka10080 with the day as base_dt."""
        key = day.strftime("%Y%m%d")
        left = [pages]

        def more(page: dict) -> bool:
            left[0] -= 1
            rows = page.get("stk_min_pole_chart_qry") or []
            # Older pages belong to earlier days once a page ends before this day.
            return left[0] > 0 and bool(rows) and str(rows[-1].get("cntr_tm", ""))[:8] >= key

        found = {}
        for page in self._call(token, "ka10080", {"stk_cd": symbol, "tic_scope": "1", "upd_stkpc_tp": "1", "base_dt": key}, "/api/dostk/chart", more):
            found.update({bar[1]: bar for bar in self._bars(page, key)})
        return [found[clock] for clock in sorted(found)]

    def minute_bars(self, token: str, symbol: str, until: str) -> list[tuple]:
        """The newest one-minute bars of today that start at or before `until` (HHMMSS): one page."""
        return [bar for bar in self._minutes(token, symbol, datetime.now(KST).date(), 1) if bar[1] <= until[:4]]

    def day_bars(self, token: str, symbol: str, day: date, until: str = "153000") -> list[tuple]:
        """Every one-minute bar of a past or running day up to a time."""
        return [bar for bar in self._minutes(token, symbol, day, MAX_PAGES) if bar[1] <= until[:4]]

    def market_daily_bars(self, token: str, symbol: str, first: date, until: date) -> list[dict]:
        """ka10081 adjusted bars. Keep base_dt fixed across pages so adjustments have the same basis."""
        body = {"stk_cd": symbol, "base_dt": until.isoformat().replace("-", ""), "upd_stkpc_tp": "1"}
        key = "stk_dt_pole_chart_qry"

        def more(page: dict) -> bool:
            rows = page.get(key)
            return bool(rows) and not blank(rows[-1]) and date.fromisoformat(rows[-1]["dt"].strip()) > first

        def blank(row: dict) -> bool:
            # Kiwoom answers a stock it has no bars for with one row whose every field is empty.
            return bool(row) and not any(str(value or "").strip() for value in row.values())

        def amount(row: dict, field: str):
            value = number(row[field], field)
            if not value.is_finite():
                raise BrokerError("broker_response_invalid", field)
            return abs(value)

        found = {}
        try:
            pages = self._call(token, "ka10081", body, "/api/dostk/chart", more=more)
            for page in pages:
                for row in page[key]:
                    if blank(row):
                        continue
                    day = date.fromisoformat(row["dt"].strip())
                    if not first <= day <= until or day in found:
                        continue
                    volume = amount(row, "trde_qty")
                    if volume != int(volume):
                        raise BrokerError("broker_response_invalid", "trde_qty")
                    found[day] = {
                        "symbol": symbol, "trade_date": day, "adjusted": True,
                        "open_krw": amount(row, "open_pric"), "high_krw": amount(row, "high_pric"),
                        "low_krw": amount(row, "low_pric"), "close_krw": amount(row, "cur_prc"),
                        "volume": int(volume), "turnover_krw": amount(row, "trde_prica") * 1_000_000,
                    }
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise BrokerError("broker_response_invalid", "ka10081") from exc
        return [found[day] for day in sorted(found)]

    # How many stocks go into one call of `prices`.
    PRICES_AT_ONCE = 100

    def prices(self, token: str, symbols: list[str]) -> dict[str, dict]:
        """The running day of many stocks at once: last price, high of the day and name. ka10095, the codes joined by "|"."""
        found: dict[str, dict] = {}
        for start in range(0, len(symbols), self.PRICES_AT_ONCE):
            for page in self._call(token, "ka10095", {"stk_cd": "|".join(symbols[start: start + self.PRICES_AT_ONCE])}, "/api/dostk/stkinfo"):
                for row in page.get("atn_stk_infr") or []:
                    symbol, price, high = self._symbol(row.get("stk_cd")), self._price(row.get("cur_prc")), self._price(row.get("high_pric"))
                    if symbol and price > 0 and high > 0:
                        found[symbol] = {"price": price, "high": high, "name": str(row.get("stk_nm", "")).strip()}
        return found

    def orders(self, token: str, day: date) -> list[BrokerOrder]:
        """Every order of one day (kt00007), filled or not."""
        body = {"ord_dt": day.strftime("%Y%m%d"), "qry_tp": "1", "stk_bond_tp": "1", "sell_tp": "0", "stk_cd": "", "fr_ord_no": "", "dmst_stex_tp": "%"}
        found = []
        for page in self._call(token, "kt00007", body):
            for row in page.get("acnt_ord_cntr_prps_dtl") or []:
                kind = str(row.get("io_tp_nm", ""))
                if not str(row.get("ord_no", "")).strip() or not ("매수" in kind or "매도" in kind):
                    continue
                clock = str(row.get("ord_tm", "")).strip() or "00:00:00"
                try:
                    ordered = datetime.strptime(day.isoformat() + " " + clock, "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
                except ValueError:
                    raise BrokerError("broker_response_invalid", "kt00007 ord_tm is not a time") from None
                found.append(BrokerOrder(
                    order_no=str(row["ord_no"]).strip(), order_date=day, ordered_at=ordered, symbol=self._symbol(row.get("stk_cd")), name=str(row.get("stk_nm", "")).strip(),
                    side="buy" if "매수" in kind else "sell", channel=str(row.get("comm_ord_tp", "")).strip(),
                    order_qty=int(number(row.get("ord_qty"), "ord_qty")), order_price_krw=abs(number(row.get("ord_uv"), "ord_uv")),
                    filled_qty=int(number(row.get("cntr_qty"), "cntr_qty")), fill_price_krw=abs(number(row.get("cntr_uv"), "cntr_uv")),
                    open_qty=int(number(row.get("ord_remnq") or 0, "ord_remnq")), cancelled="취소" in str(row.get("mdfy_cncl", "")), raw=row))
        return found

    AUTH_WORDS = ("토큰", "인증", "appkey", "secretkey", "8005", "8001", "8002", "8030", "8031")

    def _order_call(self, token: str, api_id: str, body: dict) -> dict:
        """One POST to the order desk (/api/dostk/ordr). The ways it can end are kept apart, because sending again is only safe in some.

        Returns the answer when the broker took it. Raises kiwoom_orders_disabled before anything is sent while the switch is off,
        order_rejected when the broker answered no, broker_unavailable or broker_auth_failed when the call never reached the
        order desk, and order_unknown when nobody can tell.
        """
        if not settings().kiwoom_orders_enabled:
            raise BrokerError("kiwoom_orders_disabled", "KIWOOM_ORDERS_ENABLED is off")
        headers = {"content-type": "application/json;charset=UTF-8", "authorization": "Bearer " + token, "api-id": api_id, "cont-yn": "N", "next-key": ""}
        for attempt in range(self.RETRIES):
            if attempt and self.before_order:
                self.before_order()
            waited = pacing.wait_turn(f"kiwoom:{self.environment}:{headers['authorization']}", self.PAUSE, self.before_order)
            try:
                latency.request(waited)
                response = self.http.post("/api/dostk/ordr", json=body, headers=headers)
                latency.response()
            except (httpx.ConnectError, httpx.ConnectTimeout) as error:
                raise BrokerError("broker_unavailable", type(error).__name__, retryable=True) from None
            except httpx.HTTPError as error:
                # The request left. Whether the order exists is not known until the broker's order list is read.
                raise BrokerError("order_unknown", type(error).__name__) from None
            # 429: refused for the number of calls a second, before the order desk. It may be tried again.
            if response.status_code != 429 or attempt == self.RETRIES - 1:
                break
            time.sleep(self.PAUSE * 4 * (attempt + 1))
        if response.status_code in (401, 403):
            raise BrokerError("broker_auth_failed", f"HTTP {response.status_code}")
        if response.status_code == 429:
            raise BrokerError("broker_unavailable", "HTTP 429", retryable=True)
        try:
            data = response.json()
        except ValueError:
            raise BrokerError("order_unknown", f"HTTP {response.status_code} without JSON") from None
        code, message = data.get("return_code"), str(data.get("return_msg", ""))[:200]
        if response.status_code < 400 and code in (0, "0") and str(data.get("ord_no", "")).strip():
            return data
        if response.status_code < 500 and code not in (0, "0", None):
            if any(word in message for word in self.AUTH_WORDS):
                raise BrokerError("broker_auth_failed", message)
            raise BrokerError("order_rejected", message)
        raise BrokerError("order_unknown", f"HTTP {response.status_code} {message}")

    def place_order(self, token: str, symbol: str, side: str, qty: int, limit_price: int) -> OrderReceipt:
        """A limit order on KRX for cash: kt10000 buys, kt10001 sells. trde_tp 0 is an ordinary limit order."""
        body = {"dmst_stex_tp": "KRX", "stk_cd": symbol, "ord_qty": str(qty), "ord_uv": str(limit_price), "trde_tp": "0", "cond_uv": ""}
        data = self._order_call(token, "kt10000" if side == "buy" else "kt10001", body)
        return OrderReceipt(order_no=str(data["ord_no"]).strip(), ref={"stk_cd": symbol})

    @staticmethod
    def order_ref(order: BrokerOrder) -> dict:
        """What a later cancel needs, taken from the broker's own row of an order whose receipt was lost."""
        return {"stk_cd": order.symbol}

    def cancel_order(self, token: str, order_no: str, ref: dict) -> None:
        """Cancels all that is left of an order (kt10003, cncl_qty 0). What already filled stays filled."""
        self._order_call(token, "kt10003", {"dmst_stex_tp": "KRX", "orig_ord_no": order_no, "stk_cd": ref.get("stk_cd", ""), "cncl_qty": "0"})

    def buying_power(self, token: str):
        """Cash that can be ordered with now (kt00001, ord_alow_amt)."""
        return number(self._call(token, "kt00001", {"qry_tp": "3"})[0].get("ord_alow_amt"), "ord_alow_amt")

    def cash_flows(self, token: str, start: date, end: date) -> list[BrokerCashFlow]:
        """Deposits and withdrawals of the days in the range (kt00015, kind 1). The range is one year at most.

        Trades are not in this list. Dividends, interest and lending fees are, beside the investor's own transfers:
        the remark tells them apart.
        """
        body = {"strt_dt": start.strftime("%Y%m%d"), "end_dt": end.strftime("%Y%m%d"), "tp": "1", "stk_cd": "", "crnc_cd": "", "gds_tp": "0", "frgn_stex_code": "", "dmst_stex_tp": "%"}
        found = []
        for page in self._call(token, "kt00015", body):
            for row in page.get("trst_ovrl_trde_prps_array") or []:
                kind = str(row.get("io_tp_nm", ""))
                if not ("입금" in kind or "출금" in kind):
                    continue
                try:
                    day = datetime.strptime(str(row.get("trde_dt", "")).strip(), "%Y%m%d").date()
                except ValueError:
                    raise BrokerError("broker_response_invalid", "kt00015 trde_dt is not a date") from None
                amount = abs(number(row.get("exct_amt"), "exct_amt"))
                if amount > 0:
                    found.append(BrokerCashFlow(day=day, ref=day.strftime("%Y%m%d") + "-" + str(row.get("trde_no", "")).strip(), direction="in" if "입금" in kind else "out",
                                                amount_krw=amount, remark=str(row.get("rmrk_nm", "")).strip()))
        return found

    def realized(self, token: str, start: date, end: date) -> list[BrokerRealized]:
        """Realized profit per day and stock over a period (ka10073)."""
        found = []
        for page in self._call(token, "ka10073", {"stk_cd": "", "strt_dt": start.strftime("%Y%m%d"), "end_dt": end.strftime("%Y%m%d")}):
            for row in page.get("dt_stk_rlzt_pl") or []:
                quantity = int(number(row.get("cntr_qty") or 0, "cntr_qty"))
                if quantity <= 0 or not str(row.get("dt", "")).strip():
                    continue
                rate = str(row.get("pl_rt", "")).strip()
                found.append(BrokerRealized(
                    day=datetime.strptime(str(row["dt"]).strip(), "%Y%m%d").date(), symbol=self._symbol(row.get("stk_cd")), name=str(row.get("stk_nm", "")).strip(), qty=quantity,
                    buy_price_krw=abs(number(row.get("buy_uv"), "buy_uv")), sell_price_krw=abs(number(row.get("cntr_pric"), "cntr_pric")),
                    net_pnl_krw=number(row.get("tdy_sel_pl"), "tdy_sel_pl"), return_pct=number(rate, "pl_rt") if rate else None,
                    fee_krw=abs(number(row.get("tdy_trde_cmsn") or 0, "tdy_trde_cmsn")), tax_krw=abs(number(row.get("tdy_trde_tax") or 0, "tdy_trde_tax"))))
        return found

    # orderWarning of ka10099. The document spells 5 as "투자경과".
    WARNINGS = {"2": "정리매매", "3": "단기과열", "4": "투자위험", "5": "투자경고"}
    CAUTIONS = ("투자위험", "투자경고", "투자주의환기종목", "투자주의", "단기과열")

    def stock_list(self, token: str) -> list[StockInfo]:
        """Every stock on KOSPI and KOSDAQ with its trading state (ka10099). A delisted stock is not in the list."""
        found = []
        for market, code in (("KOSPI", "0"), ("KOSDAQ", "10")):
            for page in self._call(token, "ka10099", {"mrkt_tp": code}, "/api/dostk/stkinfo"):
                for row in page.get("list") or []:
                    audit = str(row.get("auditInfo", "")).strip()
                    states = {audit, *str(row.get("state", "")).split("|")}
                    caution = self.WARNINGS.get(str(row.get("orderWarning", "")).strip()) or next((c for c in self.CAUTIONS if c in states), None)
                    symbol = self._symbol(row.get("code"))
                    if symbol:
                        found.append(StockInfo(symbol=symbol, name=str(row.get("name", "")).strip() or symbol, market=market,
                                               halted="거래정지" in states, managed="관리종목" in states, caution=caution))
        return found

    def themes(self, token: str) -> list[dict]:
        """Every theme group with the change of the day (ka90001), highest first."""
        number = lambda value: str(value or "0").replace("+", "").strip() or "0"  # noqa: E731
        body = {"qry_tp": "0", "stk_cd": "", "date_tp": "1", "thema_nm": "", "flu_pl_amt_tp": "3", "stex_tp": "1"}
        return [{"theme_code": str(r["thema_grp_cd"]).strip(), "name": str(r.get("thema_nm", "")).strip(), "stock_count": int(number(r.get("stk_num"))),
                 "rising_count": int(number(r.get("rising_stk_num"))), "falling_count": int(number(r.get("fall_stk_num"))), "change_pct": number(r.get("flu_rt")),
                 "period_return_pct": number(r.get("dt_prft_rt")), "main_stocks": str(r.get("main_stk", "")).strip()}
                for page in self._call(token, "ka90001", body, "/api/dostk/thme") for r in page.get("thema_grp") or [] if str(r.get("thema_grp_cd", "")).strip()]

    # The kinds of investor of ka10064, by our names.
    INVESTORS = {"frgnr_invsr": "foreign_mkrw", "orgn": "institution_mkrw", "invtrt": "trust_mkrw", "insrnc": "insurance_mkrw", "bank": "bank_mkrw",
                 "penfnd_etc": "pension_mkrw", "etc_corp": "corporate_mkrw", "natn": "state_mkrw"}

    def intraday_investors(self, token: str, symbol: str) -> list[dict]:
        """Net buying of one stock today by kind of investor, in million won and cumulative, at each time the broker estimated it (ka10064).

        There is no date to ask for: the answer is today's, also after the close. The row of 09:00, all zero, is left out.
        """
        body = {"mrkt_tp": "000", "amt_qty_tp": "1", "trde_tp": "0", "stk_cd": symbol}
        rows = [r for page in self._call(token, "ka10064", body, "/api/dostk/chart") for r in page.get("opmr_invsr_trde_chart") or []]
        found = {}
        for r in rows:
            at = str(r.get("tm", "")).strip()[:4]
            if len(at) == 4 and at.isdigit() and at != "0900":
                found[at] = {"at": at, **{ours: int(float(str(r.get(theirs) or "0").replace("+", "").strip() or 0)) for theirs, ours in self.INVESTORS.items()}}
        return [found[k] for k in sorted(found)]

    def investor_daily_detail(self, token: str, symbol: str, until: date, pages: int = 1) -> list[dict]:
        """Daily net buying by investor entity in million won via ka10060 (up to ~100 trading days per page)."""
        body = {"dt": until.strftime("%Y%m%d"), "stk_cd": symbol, "amt_qty_tp": "1", "trde_tp": "0", "unit_tp": "1000"}
        left = [max(1, pages)]

        def more(page: dict) -> bool:
            left[0] -= 1
            return left[0] > 0 and bool(page.get("stk_invsr_orgn_chart"))

        def num(value) -> int:
            text = str(value or "0").replace("+", "").strip()
            return int(float(text)) if text else 0

        found: dict[date, dict] = {}
        for page in self._call(token, "ka10060", body, "/api/dostk/chart", more=more):
            for r in page.get("stk_invsr_orgn_chart") or []:
                stamp = str(r.get("dt", "")).strip()
                if len(stamp) != 8 or not stamp.isdigit():
                    continue
                day = datetime.strptime(stamp, "%Y%m%d").date()
                if day in found:
                    continue
                found[day] = {
                    "trade_date": day,
                    "close_krw": abs(num(r.get("cur_prc"))),
                    "foreign_mkrw": num(r.get("frgnr_invsr")),
                    "institution_mkrw": num(r.get("orgn")),
                    "etc_corp_mkrw": num(r.get("etc_corp")),
                }
        return list(found.values())

    def theme_stocks(self, token: str, theme_code: str) -> list[dict]:
        """The stocks of one theme with the price now and the volume so far (ka90002)."""
        number = lambda value: abs(int(float(str(value or "0").replace("+", "").strip() or 0)))  # noqa: E731
        body = {"date_tp": "1", "thema_grp_cd": theme_code, "stex_tp": "1"}
        return [{"symbol": self._symbol(r.get("stk_cd")), "name": str(r.get("stk_nm", "")).strip(), "price_krw": number(r.get("cur_prc")), "volume": number(r.get("acc_trde_qty")),
                 "change_pct": str(r["flu_rt"]).strip() if r.get("flu_rt") is not None and str(r["flu_rt"]).strip() else None}
                for page in self._call(token, "ka90002", body, "/api/dostk/thme") for r in page.get("thema_comp_stk") or [] if self._symbol(r.get("stk_cd"))]

    def account_numbers(self, token: str) -> list[str]:
        raw = self._call(token, "ka00001", {})[0].get("acctNo")
        values = raw if isinstance(raw, list) else str(raw or "").replace(",", ";").split(";")
        numbers = [digits(str(v)) for v in values if digits(str(v))]
        if not numbers:
            raise BrokerError("broker_response_invalid", "ka00001 returned no account number")
        return numbers

    def balance(self, token: str, account_number: str = "") -> Balance:
        deposit = self._call(token, "kt00001", {"qry_tp": "3"})[0]
        pages = self._call(token, "kt00018", {"qry_tp": "1", "dmst_stex_tp": "KRX"})
        first = pages[0]
        positions = []
        for page in pages:
            for row in page.get("acnt_evlt_remn_indv_tot") or []:
                quantity = int(number(row.get("rmnd_qty"), "rmnd_qty"))
                if quantity <= 0:
                    continue
                code = str(row.get("stk_cd", "")).strip()
                positions.append(
                    Position(
                        # "A005930": one letter for the kind of security, then the six-character code.
                        symbol=code[1:] if len(code) == 7 and code[0].isalpha() else code,
                        name=str(row.get("stk_nm", "")).strip(),
                        position_qty=quantity,
                        sellable_qty=int(number(row.get("trde_able_qty"), "trde_able_qty")),
                        avg_price_krw=abs(number(row.get("pur_pric"), "pur_pric")),
                        price_krw=abs(number(row.get("cur_prc"), "cur_prc")),
                        value_krw=number(row.get("evlt_amt"), "evlt_amt"),
                        valuation_pnl_krw=number(row.get("evltv_prft"), "evltv_prft"),
                    )
                )
        return Balance(
            # D+2 deposit: today's trades are already in the holdings, so the cash beside them is the settled amount.
            cash_krw=number(deposit.get("d2_entra"), "d2_entra"),
            buying_power_krw=number(deposit.get("ord_alow_amt"), "ord_alow_amt"),
            equity_krw=number(first.get("prsm_dpst_aset_amt"), "prsm_dpst_aset_amt"),
            positions=positions,
        )
