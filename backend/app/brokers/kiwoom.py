"""Kiwoom REST API: token, account number and balance.

Fields follow the Kiwoom REST API document (au10001, ka00001, kt00001, kt00018).
A Kiwoom app key belongs to one account, so the key itself tells which account it is.
"""
from datetime import datetime

import httpx

from .base import KST, TIMEOUT, Balance, BrokerError, Position, Token, digits, number

HOSTS = {"real": "https://api.kiwoom.com", "paper": "https://mockapi.kiwoom.com"}
MAX_PAGES = 20


class Kiwoom:
    name = "kiwoom"

    def __init__(self, environment: str, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(base_url=HOSTS[environment], timeout=TIMEOUT, transport=transport)

    def _post(self, path: str, body: dict, headers: dict | None = None) -> httpx.Response:
        try:
            response = self.http.post(path, json=body, headers={"content-type": "application/json;charset=UTF-8", **(headers or {})})
        except httpx.HTTPError as error:
            raise BrokerError("broker_unavailable", type(error).__name__, retryable=True) from None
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

    def _call(self, token: str, api_id: str, body: dict) -> list[dict]:
        """One TR, following cont-yn until the last page."""
        pages: list[dict] = []
        headers = {"authorization": "Bearer " + token, "api-id": api_id}
        for _ in range(MAX_PAGES):
            response = self._post("/api/dostk/acnt", body, headers)
            pages.append(response.json())
            if response.headers.get("cont-yn") != "Y":
                break
            headers = {**headers, "cont-yn": "Y", "next-key": response.headers.get("next-key", "")}
        return pages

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
