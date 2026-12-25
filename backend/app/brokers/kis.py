"""Korea Investment & Securities Open API: token, domestic stock balance, buying power, orders and realized profit.

Follows the official examples (koreainvestment/open-trading-api). Every call here reads. None sends an order.
"""
import time
from datetime import date, datetime

import httpx

from . import latency, pacing
from .base import KST, TIMEOUT, Balance, BrokerError, BrokerOrder, BrokerRealized, OrderReceipt, Position, Token, digits, number

HOSTS = {"real": "https://openapi.koreainvestment.com:9443", "paper": "https://openapivts.koreainvestment.com:29443"}
TRADING = "/uapi/domestic-stock/v1/trading/"
QUOTES = "/uapi/domestic-stock/v1/quotations/"
WORLD_QUOTES = "/uapi/overseas-price/v1/quotations/"
FUTURES_QUOTES = "/uapi/domestic-futureoption/v1/quotations/"
DEPOSITORY = "/uapi/domestic-stock/v1/ksdinfo/"
BALANCE_TR = {"real": "TTTC8434R", "paper": "VTTC8434R"}
BUYING_POWER_TR = {"real": "TTTC8908R", "paper": "VTTC8908R"}
# Orders of the last three months. Older ones need another TR, which the sync does not use.
ORDERS_TR = {"real": "TTTC0081R", "paper": "VTTC0081R"}
ORDER_TR = {("real", "buy"): "TTTC0012U", ("real", "sell"): "TTTC0011U", ("paper", "buy"): "VTTC0012U", ("paper", "sell"): "VTTC0011U"}
CANCEL_TR = {"real": "TTTC0013U", "paper": "VTTC0013U"}
# Realized profit by day and stock. The paper host does not offer it.
REALIZED_TR = "TTTC8715R"
MAX_PAGES = 20


class Kis:
    name = "kis"

    def __init__(self, environment: str, transport: httpx.BaseTransport | None = None):
        self.environment = environment
        self.http = httpx.Client(base_url=HOSTS[environment], timeout=TIMEOUT, transport=transport)
        self.secret: dict = {}
        self.before_order = None

    def use(self, secret: dict) -> None:
        """Every KIS call needs the app key, the app secret and the account number. They are kept for the calls that follow."""
        self.secret = secret

    def _send(self, method: str, path: str, busy_ok: bool = False, **kwargs) -> httpx.Response:
        """`busy_ok` hands back a "too many calls a second" answer instead of raising, so the caller can wait and try again."""
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            raise BrokerError("broker_unavailable", type(error).__name__, retryable=True) from None
        # KIS answers an expired or revoked token with HTTP 500 and EGW00121 to EGW00123. That is a refusal, not an outage.
        if response.status_code in (401, 403) or (response.status_code >= 500 and "EGW0012" in self._message(response)):
            raise BrokerError("broker_auth_failed", f"HTTP {response.status_code} {self._message(response)}")
        if busy_ok and response.status_code >= 500 and any(code in self._message(response) for code in ("EGW00201", "EGW00215")):
            return response
        if response.status_code >= 500 or response.status_code == 429:
            raise BrokerError("broker_unavailable", f"HTTP {response.status_code} {self._message(response)}", retryable=True)
        return response

    @staticmethod
    def _message(response: httpx.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            return ""
        return " ".join(str(data.get(k, "")) for k in ("error_code", "error_description", "msg_cd", "msg1")).strip()[:200]

    def issue_token(self, app_key: str, app_secret: str) -> Token:
        response = self._send("POST", "/oauth2/tokenP", json={"grant_type": "client_credentials", "appkey": app_key, "appsecret": app_secret})
        data = response.json() if response.content else {}
        if response.status_code >= 400 or not data.get("access_token"):
            raise BrokerError("broker_auth_failed", self._message(response) or "no token")
        expires = datetime.strptime(data["access_token_token_expired"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
        return Token(data["access_token"], expires)

    def account_numbers(self, token: str) -> list[str]:
        # A KIS key can reach several accounts and no call lists them, so the user names the account.
        return []

    # The host allows 20 calls a second (paper: 2), but the ledger behind the account TRs refuses far fewer with EGW00215.
    # Measured on a real account in November 2026: calls 0.06 seconds apart failed one time in four.
    PAUSE = {"real": 0.35, "paper": 0.55}
    # Waits before trying again after "too many calls a second" (EGW00201, EGW00215).
    BUSY_WAITS = (1.0, 2.0)

    def _pace(self, recheck=None, *, quote=False) -> float:
        interval = self.QUOTE_PAUSE if quote else self.PAUSE[self.environment]
        group = "quotes" if quote else "ledger"
        return pacing.wait_turn(f"kis:{group}:{self.environment}:{self.secret.get('app_key', '')}", interval, recheck)

    def _pages(self, token: str, name: str, tr_id: str, params: dict) -> list[dict]:
        """One trading TR for the account in use, following tr_cont until the last page."""
        account = digits(self.secret.get("account_number", ""))
        params = {"CANO": account[:8], "ACNT_PRDT_CD": account[8:10] or "01", **params}
        headers = {"content-type": "application/json; charset=utf-8", "authorization": "Bearer " + token, "appkey": self.secret.get("app_key", ""),
                   "appsecret": self.secret.get("app_secret", ""), "tr_id": tr_id, "custtype": "P", "tr_cont": ""}
        pages: list[dict] = []
        for _ in range(MAX_PAGES):
            for wait in (*self.BUSY_WAITS, None):
                self._pace()
                response = self._send("GET", TRADING + name, params=params, headers=headers, busy_ok=wait is not None)
                if response.status_code < 500 or wait is None:
                    break
                time.sleep(wait)
            try:
                data = response.json()
            except ValueError:
                raise BrokerError("broker_response_invalid", f"{name} did not return JSON") from None
            if response.status_code >= 400 or str(data.get("rt_cd")) != "0":
                message = self._message(response)
                # EGW00121 to EGW00123: invalid or expired token. EGW00002 and the like: key problems.
                auth = any(word in message for word in ("EGW001", "EGW002", "token", "appkey", "AppKey"))
                # A key that cannot see the account the user named: KIS reports it as an invalid account.
                mismatch = any(word in message for word in ("계좌", "INVALID_CHECK_ACNO"))
                code = "broker_auth_failed" if auth else "account_mismatch" if mismatch else "broker_unavailable"
                raise BrokerError(code, message, retryable=code == "broker_unavailable")
            pages.append(data)
            if response.headers.get("tr_cont") not in ("M", "F"):
                break
            params = {**params, "CTX_AREA_FK100": data.get("ctx_area_fk100", ""), "CTX_AREA_NK100": data.get("ctx_area_nk100", "")}
            headers = {**headers, "tr_cont": "N"}
        return pages

    def balance(self, token: str, account_number: str = "", app_key: str = "", app_secret: str = "") -> Balance:
        if account_number:
            self.use({"account_number": account_number, "app_key": app_key, "app_secret": app_secret})
        params = {"AFHR_FLPR_YN": "N", "OFL_YN": "", "INQR_DVSN": "02", "UNPR_DVSN": "01", "FUND_STTL_ICLD_YN": "N", "FNCG_AMT_AUTO_RDPT_YN": "N", "PRCS_DVSN": "00",
                  "CTX_AREA_FK100": "", "CTX_AREA_NK100": ""}
        positions: list[Position] = []
        summary: dict = {}
        for data in self._pages(token, "inquire-balance", BALANCE_TR[self.environment], params):
            for row in data.get("output1") or []:
                quantity = int(number(row.get("hldg_qty"), "hldg_qty"))
                if quantity <= 0:
                    continue
                positions.append(Position(
                    symbol=str(row.get("pdno", "")).strip(), name=str(row.get("prdt_name", "")).strip(), position_qty=quantity,
                    sellable_qty=int(number(row.get("ord_psbl_qty"), "ord_psbl_qty")), avg_price_krw=number(row.get("pchs_avg_pric"), "pchs_avg_pric"),
                    price_krw=number(row.get("prpr"), "prpr"), value_krw=number(row.get("evlu_amt"), "evlu_amt"), valuation_pnl_krw=number(row.get("evlu_pfls_amt"), "evlu_pfls_amt")))
            output2 = data.get("output2") or []
            if output2:
                summary = output2[0] if isinstance(output2, list) else output2
        if not summary:
            raise BrokerError("broker_response_invalid", "inquire-balance returned no output2")
        return Balance(
            # D+2 settled deposit, the same basis as Kiwoom's d2_entra.
            cash_krw=number(summary.get("prvs_rcdl_excc_amt"), "prvs_rcdl_excc_amt"),
            buying_power_krw=self.buying_power(token),
            equity_krw=number(summary.get("tot_evlu_amt"), "tot_evlu_amt"),
            positions=positions,
        )

    def buying_power(self, token: str):
        """Cash that can buy without credit (inquire-psbl-order, nrcvb_buy_amt). None when the broker does not answer it: the balance is still good."""
        params = {"PDNO": "", "ORD_UNPR": "", "ORD_DVSN": "01", "CMA_EVLU_AMT_ICLD_YN": "N", "OVRS_ICLD_YN": "N"}
        try:
            output = self._pages(token, "inquire-psbl-order", BUYING_POWER_TR[self.environment], params)[0].get("output") or {}
            return number(output.get("nrcvb_buy_amt"), "nrcvb_buy_amt")
        except BrokerError as error:
            if error.code == "broker_auth_failed":
                raise
            return None

    def orders(self, token: str, day: date) -> list[BrokerOrder]:
        """Every order of one day (inquire-daily-ccld), filled or not."""
        stamp = day.strftime("%Y%m%d")
        params = {"INQR_STRT_DT": stamp, "INQR_END_DT": stamp, "SLL_BUY_DVSN_CD": "00", "PDNO": "", "CCLD_DVSN": "00", "INQR_DVSN": "01", "INQR_DVSN_3": "00",
                  "ORD_GNO_BRNO": "", "ODNO": "", "INQR_DVSN_1": "", "CTX_AREA_FK100": "", "CTX_AREA_NK100": "", "EXCG_ID_DVSN_CD": "ALL"}
        found = []
        for data in self._pages(token, "inquire-daily-ccld", ORDERS_TR[self.environment], params):
            for row in data.get("output1") or []:
                side = {"01": "sell", "02": "buy"}.get(str(row.get("sll_buy_dvsn_cd", "")).strip())
                if not str(row.get("odno", "")).strip() or not side:
                    continue
                clock = str(row.get("ord_tmd", "")).strip() or "000000"
                try:
                    ordered = datetime.strptime(stamp + clock, "%Y%m%d%H%M%S").replace(tzinfo=KST)
                except ValueError:
                    raise BrokerError("broker_response_invalid", "inquire-daily-ccld ord_tmd is not a time") from None
                found.append(BrokerOrder(
                    order_no=str(row["odno"]).strip(), order_date=day, ordered_at=ordered, symbol=str(row.get("pdno", "")).strip(), name=str(row.get("prdt_name", "")).strip(),
                    # KIS does not say where an order came from. The kind of order, such as 지정가, stands in the channel field, as in the records moved from MyFin.
                    side=side, channel=str(row.get("ord_dvsn_name", "")).strip(),
                    order_qty=int(number(row.get("ord_qty"), "ord_qty")), order_price_krw=number(row.get("ord_unpr") or 0, "ord_unpr"),
                    filled_qty=int(number(row.get("tot_ccld_qty") or 0, "tot_ccld_qty")), fill_price_krw=number(row.get("avg_prvs") or 0, "avg_prvs"),
                    open_qty=int(number(row.get("rmn_qty") or 0, "rmn_qty")), cancelled=str(row.get("cncl_yn", "")).strip() == "Y", raw=row))
        return found

    def realized(self, token: str, start: date, end: date) -> list[BrokerRealized]:
        """Realized profit per day and stock over a period (inquire-period-trade-profit). Real accounts only."""
        if self.environment != "real":
            return []
        params = {"SORT_DVSN": "01", "INQR_STRT_DT": start.strftime("%Y%m%d"), "INQR_END_DT": end.strftime("%Y%m%d"), "CBLC_DVSN": "00", "PDNO": "",
                  "CTX_AREA_FK100": "", "CTX_AREA_NK100": ""}
        found = []
        for data in self._pages(token, "inquire-period-trade-profit", REALIZED_TR, params):
            for row in data.get("output1") or []:
                quantity = int(number(row.get("sll_qty") or 0, "sll_qty"))
                if quantity <= 0 or not str(row.get("trad_dt", "")).strip():
                    continue
                rate = str(row.get("pfls_rt", "")).strip()
                found.append(BrokerRealized(
                    day=datetime.strptime(str(row["trad_dt"]).strip(), "%Y%m%d").date(), symbol=str(row.get("pdno", "")).strip(), name=str(row.get("prdt_name", "")).strip(), qty=quantity,
                    buy_price_krw=number(row.get("pchs_unpr") or 0, "pchs_unpr"), sell_price_krw=number(row.get("sll_pric") or 0, "sll_pric"),
                    net_pnl_krw=number(row.get("rlzt_pfls"), "rlzt_pfls"), return_pct=number(rate, "pfls_rt") if rate else None,
                    fee_krw=abs(number(row.get("fee") or 0, "fee")), tax_krw=abs(number(row.get("tl_tax") or 0, "tl_tax"))))
        return found

    def _order_call(self, token: str, name: str, tr_id: str, body: dict) -> dict:
        """One POST that changes an order. The three ways it can end are kept apart, because sending again is only safe in one.

        Returns the output when the broker took it. Raises order_rejected when the broker answered no, broker_unavailable or
        broker_auth_failed when the call never reached the order desk, and order_unknown when nobody can tell.
        """
        account = digits(self.secret.get("account_number", ""))
        headers = {"content-type": "application/json; charset=utf-8", "authorization": "Bearer " + token, "appkey": self.secret.get("app_key", ""),
                   "appsecret": self.secret.get("app_secret", ""), "tr_id": tr_id, "custtype": "P"}
        payload = {"CANO": account[:8], "ACNT_PRDT_CD": account[8:10] or "01", **body}
        for attempt, wait in enumerate((*self.BUSY_WAITS, None)):
            if attempt and self.before_order:
                self.before_order()
            waited = self._pace(self.before_order)
            try:
                latency.request(waited)
                response = self.http.post(TRADING + name, json=payload, headers=headers)
                latency.response()
            except (httpx.ConnectError, httpx.ConnectTimeout) as error:
                raise BrokerError("broker_unavailable", type(error).__name__, retryable=True) from None
            except httpx.HTTPError as error:
                # The request left. Whether the order exists is not known until the broker's order list is read.
                raise BrokerError("order_unknown", type(error).__name__) from None
            message = self._message(response)
            if any(code in message for code in ("EGW00201", "EGW00215")) and wait is not None:
                time.sleep(wait)
                continue
            break
        if "EGW0012" in message or response.status_code in (401, 403):
            raise BrokerError("broker_auth_failed", message)
        try:
            data = response.json()
        except ValueError:
            raise BrokerError("order_unknown", f"HTTP {response.status_code} without JSON") from None
        if str(data.get("rt_cd")) == "0" and (data.get("output") or {}).get("ODNO"):
            return data["output"]
        if any(code in message for code in ("EGW00201", "EGW00215")):
            # Too many calls a second: the gateway turned it away before the order desk. It may be tried again.
            raise BrokerError("broker_unavailable", message, retryable=True)
        if "EGW" in message or ("rt_cd" in data and response.status_code < 500):
            # The order desk or the gateway answered and refused.
            raise BrokerError("order_rejected", message)
        raise BrokerError("order_unknown", f"HTTP {response.status_code} {message}")

    def place_order(self, token: str, symbol: str, side: str, qty: int, limit_price: int) -> OrderReceipt:
        """A limit order on KRX for cash (order-cash)."""
        body = {"PDNO": symbol, "ORD_DVSN": "00", "ORD_QTY": str(qty), "ORD_UNPR": str(limit_price), "EXCG_ID_DVSN_CD": "KRX"}
        if side == "sell":
            body["SLL_TYPE"] = "01"
        output = self._order_call(token, "order-cash", ORDER_TR[(self.environment, side)], body)
        return OrderReceipt(order_no=str(output["ODNO"]).strip(), ref={"KRX_FWDG_ORD_ORGNO": str(output.get("KRX_FWDG_ORD_ORGNO", "")).strip()})

    @staticmethod
    def order_ref(order: BrokerOrder) -> dict:
        """What a later cancel needs, taken from the broker's own row of an order whose receipt was lost."""
        return {"KRX_FWDG_ORD_ORGNO": str((order.raw or {}).get("ord_gno_brno", "")).strip()}

    def cancel_order(self, token: str, order_no: str, ref: dict) -> None:
        """Cancels all that is left of an order (order-rvsecncl). What already filled stays filled."""
        body = {"KRX_FWDG_ORD_ORGNO": ref.get("KRX_FWDG_ORD_ORGNO", ""), "ORGN_ODNO": order_no, "ORD_DVSN": "00", "RVSE_CNCL_DVSN_CD": "02", "ORD_QTY": "0", "ORD_UNPR": "0",
                "QTY_ALL_ORD_YN": "Y", "EXCG_ID_DVSN_CD": "KRX"}
        self._order_call(token, "order-rvsecncl", CANCEL_TR[self.environment], body)

    # Quote calls are counted apart from the account ledger and take the documented 20 a second.
    QUOTE_PAUSE = 0.07

    def _quote(self, token: str, name: str, tr_id: str, params: dict, base: str = QUOTES) -> dict:
        headers = {"content-type": "application/json; charset=utf-8", "authorization": "Bearer " + token, "appkey": self.secret.get("app_key", ""),
                   "appsecret": self.secret.get("app_secret", ""), "tr_id": tr_id, "custtype": "P"}
        for wait in (*self.BUSY_WAITS, None):
            self._pace(quote=True)
            response = self._send("GET", base + name, params=params, headers=headers, busy_ok=wait is not None)
            if response.status_code < 500 or wait is None:
                break
            time.sleep(wait)
        try:
            data = response.json()
        except ValueError:
            raise BrokerError("broker_response_invalid", f"{name} did not return JSON") from None
        if str(data.get("rt_cd")) != "0":
            raise BrokerError("broker_unavailable", self._message(response), retryable=True)
        return data

    def past_daily_bars(self, token: str, symbol: str, first: date, until: date) -> list[dict]:
        """The newest 100 adjusted daily bars between two days (FHKST03010100), newest first. It also answers for
        stocks that have left the exchange. Empty when there is no bar in the range."""
        data = self._quote(token, "inquire-daily-itemchartprice", "FHKST03010100", {
            "FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol, "FID_INPUT_DATE_1": first.strftime("%Y%m%d"),
            "FID_INPUT_DATE_2": until.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D", "FID_ORG_ADJ_PRC": "0"})
        rows = [row for row in data.get("output2") or [] if str(row.get("stck_bsop_date") or "").strip()]
        try:
            return [{"symbol": symbol, "trade_date": date.fromisoformat(row["stck_bsop_date"].strip()), "adjusted": True,
                     "open_krw": number(row["stck_oprc"], "stck_oprc"), "high_krw": number(row["stck_hgpr"], "stck_hgpr"),
                     "low_krw": number(row["stck_lwpr"], "stck_lwpr"), "close_krw": number(row["stck_clpr"], "stck_clpr"),
                     "volume": int(number(row["acml_vol"], "acml_vol")), "turnover_krw": number(row["acml_tr_pbmn"], "acml_tr_pbmn")} for row in rows]
        except (KeyError, ValueError) as exc:
            raise BrokerError("broker_response_invalid", "FHKST03010100") from exc

    @staticmethod
    def _bars(rows: list[dict]) -> list[tuple[str, str, float, float, float, float, int]]:
        """(YYYYMMDD, HHMM, open, high, low, close, volume), oldest first. Rows without a price are left out."""
        found = []
        for row in rows:
            clock, close = str(row.get("stck_cntg_hour", "")).strip(), str(row.get("stck_prpr", "")).strip()
            if len(clock) < 4 or not close or float(close) <= 0:
                continue
            found.append((str(row.get("stck_bsop_date", "")).strip(), clock[:4], float(row["stck_oprc"]), float(row["stck_hgpr"]), float(row["stck_lwpr"]), float(close), int(float(row.get("cntg_vol") or 0))))
        return sorted(found)

    def minute_bars(self, token: str, symbol: str, until: str) -> list[tuple]:
        """The 30 one-minute bars of today that end at or before `until` (HHMMSS). inquire-time-itemchartprice."""
        params = {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol, "FID_INPUT_HOUR_1": until, "FID_PW_DATA_INCU_YN": "N", "FID_ETC_CLS_CODE": ""}
        return self._bars(self._quote(token, "inquire-time-itemchartprice", "FHKST03010200", params).get("output2") or [])

    def minute_bars_of(self, token: str, symbol: str, day: date, until: str) -> list[tuple]:
        """Up to 120 one-minute bars of a past day that end at or before `until`. The broker keeps about a year. inquire-time-dailychartprice."""
        params = {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol, "FID_INPUT_HOUR_1": until, "FID_INPUT_DATE_1": day.strftime("%Y%m%d"), "FID_PW_DATA_INCU_YN": "N",
                  "FID_FAKE_TICK_INCU_YN": ""}
        return [b for b in self._bars(self._quote(token, "inquire-time-dailychartprice", "FHKST03010230", params).get("output2") or []) if b[0] == day.strftime("%Y%m%d")]

    def listed_shares(self, token: str, symbol: str) -> int | None:
        """How many common shares of a stock are listed. inquire-price."""
        row = self._quote(token, "inquire-price", "FHKST01010100", {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol}).get("output") or {}
        return int(row.get("lstn_stcn") or 0) or None

    # The broker takes this many stocks in one call of `prices`.
    PRICES_AT_ONCE = 30

    def prices(self, token: str, symbols: list[str]) -> dict[str, dict]:
        """The running day of many stocks at once: last price, high of the day and name. intstock-multprice, 30 stocks a call.

        A stock the broker leaves out, or that has not traded today, is not in the answer.
        """
        found: dict[str, dict] = {}
        for start in range(0, len(symbols), self.PRICES_AT_ONCE):
            params = {}
            for n, symbol in enumerate(symbols[start: start + self.PRICES_AT_ONCE], 1):
                params[f"FID_COND_MRKT_DIV_CODE_{n}"], params[f"FID_INPUT_ISCD_{n}"] = "J", symbol
            for row in self._quote(token, "intstock-multprice", "FHKST11300006", params).get("output") or []:
                symbol, price, high = str(row.get("inter_shrn_iscd", "")).strip(), float(row.get("inter2_prpr") or 0), float(row.get("inter2_hgpr") or 0)
                if symbol and price > 0 and high > 0:
                    found[symbol] = {"price": price, "high": high, "name": str(row.get("inter_kor_isnm", "")).strip()}
        return found

    def supply_ranking(self, token: str, market: str, who: str) -> list[dict]:
        """The broker's running estimate of what foreigners and institutions bought today: the 30 stocks they bought most, by amount.

        market: "0001" KOSPI, "1001" KOSDAQ. who: "0" both together, "1" foreigners, "2" institutions.
        The estimate is published a few times a day (about 09:30, 10:00, 11:20, 13:20, 14:30). Amounts are in million won.
        """
        params = {"FID_COND_MRKT_DIV_CODE": "V", "FID_COND_SCR_DIV_CODE": "16449", "FID_INPUT_ISCD": market, "FID_DIV_CLS_CODE": "1", "FID_RANK_SORT_CLS_CODE": "0", "FID_ETC_CLS_CODE": who}
        number = lambda row, key: int(float(str(row.get(key) or "0").strip() or 0))  # noqa: E731
        return [{"symbol": str(r["mksc_shrn_iscd"]).strip(), "name": str(r.get("hts_kor_isnm", "")).strip(), "price_krw": number(r, "stck_prpr"),
                 "foreign_qty": number(r, "frgn_ntby_qty"), "institution_qty": number(r, "orgn_ntby_qty"),
                 "foreign_mkrw": number(r, "frgn_ntby_tr_pbmn"), "institution_mkrw": number(r, "orgn_ntby_tr_pbmn")}
                for r in self._quote(token, "foreign-institution-total", "FHPTJ04400000", params).get("output") or [] if str(r.get("mksc_shrn_iscd", "")).strip()]

    # The five times of day of the estimate, by the code the broker gives them.
    ESTIMATE_TIMES = {"1": "0930", "2": "1000", "3": "1120", "4": "1320", "5": "1430"}

    def investor_estimate(self, token: str, symbol: str) -> list[dict]:
        """What foreigners and institutions had bought of one stock today at each time the estimate was published (HHPTJ04160200).

        Shares, cumulative from the open. The same estimate as `supply_ranking`, for any stock. Today only: there is no day to ask for.
        """
        number = lambda row, key: int(float(str(row.get(key) or "0").strip() or 0))  # noqa: E731
        rows = self._quote(token, "investor-trend-estimate", "HHPTJ04160200", {"MKSC_SHRN_ISCD": symbol}).get("output2") or []
        found = [{"at": self.ESTIMATE_TIMES[str(r.get("bsop_hour_gb", "")).strip()], "foreign_qty": number(r, "frgn_fake_ntby_qty"), "institution_qty": number(r, "orgn_fake_ntby_qty")}
                 for r in rows if str(r.get("bsop_hour_gb", "")).strip() in self.ESTIMATE_TIMES]
        return sorted(found, key=lambda r: r["at"])

    def investor_daily(self, token: str, symbol: str, until: date) -> list[dict]:
        """Net buying of foreigners and institutions in one stock by day: the 30 trading days up to `until`, newest first. Amounts are in million won."""
        params = {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol, "FID_INPUT_DATE_1": until.strftime("%Y%m%d"), "FID_ORG_ADJ_PRC": "", "FID_ETC_CLS_CODE": ""}
        number = lambda row, key: int(float(str(row.get(key) or "0").strip() or 0))  # noqa: E731
        return [{"trade_date": datetime.strptime(str(r["stck_bsop_date"]), "%Y%m%d").date(), "symbol": symbol, "close_krw": number(r, "stck_clpr"),
                 "foreign_qty": number(r, "frgn_ntby_qty"), "institution_qty": number(r, "orgn_ntby_qty"),
                 "foreign_mkrw": number(r, "frgn_ntby_tr_pbmn"), "institution_mkrw": number(r, "orgn_ntby_tr_pbmn")}
                for r in self._quote(token, "investor-trade-by-stock-daily", "FHPTJ04160001", params).get("output2") or [] if str(r.get("stck_bsop_date", "")).strip()]

    @staticmethod
    def _closes(rows: list[dict], field: str) -> list[tuple[date, float]]:
        found = []
        for row in rows:
            day, value = str(row.get("stck_bsop_date", "")).strip(), str(row.get(field, "")).strip()
            if day and value:
                found.append((datetime.strptime(day, "%Y%m%d").date(), float(value)))
        return sorted(found)

    def index_days(self, token: str, code: str, start: date, end: date) -> list[tuple[date, float]]:
        """Daily closes of a Korean index, oldest first. code: "0001" KOSPI, "1001" KOSDAQ."""
        params = {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": code, "FID_INPUT_DATE_1": start.strftime("%Y%m%d"), "FID_INPUT_DATE_2": end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D"}
        return self._closes(self._quote(token, "inquire-daily-indexchartprice", "FHKUP03500100", params).get("output2") or [], "bstp_nmix_prpr")

    def world_days(self, token: str, kind: str, code: str, start: date, end: date) -> list[tuple[date, float]]:
        """Daily closes of something quoted outside the Korean stock market, oldest first.

        kind "N" is a foreign index (COMP, SPX, SOX), "X" an exchange rate (FX@KRW), "I" a bond yield (Y0202 US 10 years, Y0101 Korea 3 years).
        """
        params = {"FID_COND_MRKT_DIV_CODE": kind, "FID_INPUT_ISCD": code, "FID_INPUT_DATE_1": start.strftime("%Y%m%d"), "FID_INPUT_DATE_2": end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D"}
        return self._closes(self._quote(token, "inquire-daily-chartprice", "FHKST03030100", params, WORLD_QUOTES).get("output2") or [], "ovrs_nmix_prpr")

    def night_futures(self, token: str) -> dict | None:
        """The KOSPI 200 futures of the night session: its last price and how far that is from the day session's close, in percent.

        The broker answers the newest session only. `date` is the trading day the session follows.
        """
        params = {"FID_COND_MRKT_DIV_CODE": "CM", "FID_INPUT_ISCD": "101000", "FID_INPUT_DATE_1": "", "FID_INPUT_DATE_2": "", "FID_PERIOD_DIV_CODE": "D"}
        data = self._quote(token, "inquire-daily-fuopchartprice", "FHKIF03020100", params, FUTURES_QUOTES)
        rows, head = data.get("output2") or [], data.get("output1") or {}
        day, price, change = str((rows[0] if rows else {}).get("stck_bsop_date", "")).strip(), str(head.get("futs_prpr", "")).strip(), str(head.get("futs_prdy_ctrt", "")).strip()
        if not (day and price and change):
            return None
        return {"date": datetime.strptime(day, "%Y%m%d").date(), "close": float(price), "change_pct": float(change)}

    def market_investors(self, token: str, market: str, until: date) -> list[dict]:
        """Net buying of a whole market by day, newest first. market: "0001" KOSPI, "1001" KOSDAQ. Amounts are in million won."""
        params = {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": market, "FID_INPUT_DATE_1": until.strftime("%Y%m%d"), "FID_INPUT_ISCD_1": "KSP" if market == "0001" else "KSQ",
                  "FID_INPUT_DATE_2": until.strftime("%Y%m%d"), "FID_INPUT_ISCD_2": market}
        number = lambda row, key: int(float(str(row.get(key) or "0").strip() or 0))  # noqa: E731
        return [{"trade_date": datetime.strptime(str(r["stck_bsop_date"]), "%Y%m%d").date(), "foreign_mkrw": number(r, "frgn_ntby_tr_pbmn"), "institution_mkrw": number(r, "orgn_ntby_tr_pbmn"),
                 "individual_mkrw": number(r, "prsn_ntby_tr_pbmn")}
                for r in self._quote(token, "inquire-investor-daily-by-market", "FHPTJ04040000", params).get("output") or [] if str(r.get("stck_bsop_date", "")).strip()]

    def public_offers(self, token: str, first: date, until: date) -> tuple[list[dict], list[str]]:
        """The public offerings whose subscription starts between two days (HHKDB669108C0), as the depository lists them, and the names of those whose row could not be read.

        `listed` is None until the listing day is set. `price_krw` is 0 until the price is set. No call of the broker subscribes to one.
        """
        params = {"SHT_CD": "", "CTS": "", "F_DT": first.strftime("%Y%m%d"), "T_DT": until.strftime("%Y%m%d")}
        day = lambda text: datetime.strptime(text.strip(), "%Y/%m/%d").date()  # noqa: E731
        found, unread = [], []
        for row in self._quote(token, "pub-offer", "HHKDB669108C0", params, DEPOSITORY).get("output1") or []:
            name = str(row.get("isin_name") or row.get("sht_cd") or "").strip()
            try:
                opens, closes = str(row["subscr_dt"]).split("~")
                found.append({"symbol": str(row["sht_cd"]).strip(), "name": name, "price_krw": int(str(row["fix_subscr_pri"]).strip() or 0), "opens": day(opens), "closes": day(closes),
                              "listed": day(row["list_dt"]) if str(row.get("list_dt") or "").strip() else None, "brokers": [b.strip() for b in str(row["lead_mgr"]).split("/") if b.strip()]})
            except (KeyError, ValueError):
                unread.append(name or "이름 없음")
        return found, unread

    def trading_days(self, token: str, start: date) -> dict[date, bool]:
        """Whether the market opens, for the days from `start` on that the broker lists (chk-holiday). KIS asks for one call a day."""
        data = self._quote(token, "chk-holiday", "CTCA0903R", {"BASS_DT": start.strftime("%Y%m%d"), "CTX_AREA_NK": "", "CTX_AREA_FK": ""})
        rows = data.get("output") or []
        return {datetime.strptime(str(r["bass_dt"]), "%Y%m%d").date(): str(r.get("opnd_yn", "")).strip() == "Y" for r in rows if str(r.get("bass_dt", "")).strip()}
