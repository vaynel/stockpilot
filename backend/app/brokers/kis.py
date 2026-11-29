"""Korea Investment & Securities Open API: token and domestic stock balance.

Follows the official examples (koreainvestment/open-trading-api): /oauth2/tokenP and
/uapi/domestic-stock/v1/trading/inquire-balance with TR TTTC8434R (real) or VTTC8434R (paper).
"""
from datetime import datetime

import httpx

from .base import KST, TIMEOUT, Balance, BrokerError, Position, Token, digits, number

HOSTS = {"real": "https://openapi.koreainvestment.com:9443", "paper": "https://openapivts.koreainvestment.com:29443"}
BALANCE_TR = {"real": "TTTC8434R", "paper": "VTTC8434R"}
MAX_PAGES = 20


class Kis:
    name = "kis"

    def __init__(self, environment: str, transport: httpx.BaseTransport | None = None):
        self.environment = environment
        self.http = httpx.Client(base_url=HOSTS[environment], timeout=TIMEOUT, transport=transport)

    def _send(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            raise BrokerError("broker_unavailable", type(error).__name__, retryable=True) from None
        if response.status_code in (401, 403):
            raise BrokerError("broker_auth_failed", f"HTTP {response.status_code} {self._message(response)}")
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

    def balance(self, token: str, account_number: str, app_key: str = "", app_secret: str = "") -> Balance:
        number_digits = digits(account_number)
        params = {
            "CANO": number_digits[:8],
            "ACNT_PRDT_CD": number_digits[8:10] or "01",
            "AFHR_FLPR_YN": "N",
            "OFL_YN": "",
            "INQR_DVSN": "02",
            "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N",
            "PRCS_DVSN": "00",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        headers = {
            "content-type": "application/json; charset=utf-8",
            "authorization": "Bearer " + token,
            "appkey": app_key,
            "appsecret": app_secret,
            "tr_id": BALANCE_TR[self.environment],
            "custtype": "P",
            "tr_cont": "",
        }
        positions: list[Position] = []
        summary: dict = {}
        for _ in range(MAX_PAGES):
            response = self._send("GET", "/uapi/domestic-stock/v1/trading/inquire-balance", params=params, headers=headers)
            try:
                data = response.json()
            except ValueError:
                raise BrokerError("broker_response_invalid", "inquire-balance did not return JSON") from None
            if response.status_code >= 400 or str(data.get("rt_cd")) != "0":
                message = self._message(response)
                # EGW00121 to EGW00123: invalid or expired token. EGW00002 and the like: key problems.
                auth = any(word in message for word in ("EGW001", "EGW002", "token", "appkey", "AppKey"))
                # A key that cannot see the account the user named: KIS reports it as an invalid account.
                mismatch = any(word in message for word in ("계좌", "INVALID_CHECK_ACNO"))
                code = "broker_auth_failed" if auth else "account_mismatch" if mismatch else "broker_unavailable"
                raise BrokerError(code, message, retryable=code == "broker_unavailable")
            for row in data.get("output1") or []:
                quantity = int(number(row.get("hldg_qty"), "hldg_qty"))
                if quantity <= 0:
                    continue
                positions.append(
                    Position(
                        symbol=str(row.get("pdno", "")).strip(),
                        name=str(row.get("prdt_name", "")).strip(),
                        position_qty=quantity,
                        sellable_qty=int(number(row.get("ord_psbl_qty"), "ord_psbl_qty")),
                        avg_price_krw=number(row.get("pchs_avg_pric"), "pchs_avg_pric"),
                        price_krw=number(row.get("prpr"), "prpr"),
                        value_krw=number(row.get("evlu_amt"), "evlu_amt"),
                        valuation_pnl_krw=number(row.get("evlu_pfls_amt"), "evlu_pfls_amt"),
                    )
                )
            output2 = data.get("output2") or []
            if output2:
                summary = output2[0] if isinstance(output2, list) else output2
            if response.headers.get("tr_cont") not in ("M", "F"):
                break
            params = {**params, "CTX_AREA_FK100": data.get("ctx_area_fk100", ""), "CTX_AREA_NK100": data.get("ctx_area_nk100", "")}
            headers = {**headers, "tr_cont": "N"}
        if not summary:
            raise BrokerError("broker_response_invalid", "inquire-balance returned no output2")
        return Balance(
            # D+2 settled deposit, the same basis as Kiwoom's d2_entra.
            cash_krw=number(summary.get("prvs_rcdl_excc_amt"), "prvs_rcdl_excc_amt"),
            # The balance TR does not report buying power. It stays unknown until the order-capacity TR is added.
            buying_power_krw=None,
            equity_krw=number(summary.get("tot_evlu_amt"), "tot_evlu_amt"),
            positions=positions,
        )
