import os
from pathlib import Path

# Tests never touch the real database: they run on TEST_DATABASE_URL and stop if it is missing.
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ.setdefault("CREDENTIAL_KEY", "tNw8sVn0Qx2lH3dQe0k5aC0mY4r7b1uJ9pZ6fXcGk3E=")
# The rules of the investor are not in the repository. The tests run on two example strategies instead.
os.environ.setdefault("STOCKPILOT_STRATEGY_DIR", str(Path(__file__).parent / "strategies"))
os.environ["AUDIT_ADMIN_USER_IDS"] = "[1]"
os.environ["KIWOOM_ORDERS_ENABLED"] = "false"
os.environ["SIGNUP_MODE"] = "first_user"
# The test client speaks plain HTTP, which would not send back a cookie marked Secure.
os.environ["COOKIE_SECURE"] = "false"

import httpx
import pytest
from fastapi.testclient import TestClient

from app import brokers, sync
from app.market import bars
from app.auth import throttle
from app.db import Base, engine
from app.main import app
from app import strategy
from app.backtest import service

# The examples can be imported also when the tests run on the strategies of a server.
if str(Path(__file__).parent / "strategies") not in strategy.__path__:
    strategy.__path__.append(str(Path(__file__).parent / "strategies"))
    from app.strategy import example_high, example_range
    service.STRATEGIES.update({m.KEY: m for m in (example_high, example_range)})


class FakeBrokers:
    """Answers broker calls from the examples in the broker documents. Tests change the fields to steer a case."""

    def __init__(self):
        # symbol -> (last price, high of the day), for the call that reads many stocks at once.
        self.kiwoom_bars: dict[str, list[tuple]] = {}
        self.prices: dict[str, tuple[int, int]] = {}
        # Kiwoom ka10064 rows by symbol: (HHMMSS, foreign, institution) in million won.
        # KIS per-stock estimates by symbol: (code of the time 1..5, foreign shares, institution shares).
        self.estimates: dict[str, list[tuple[str, int, int]]] = {}
        self.intraday_investors: dict[str, list[tuple[str, int, int]]] = {}
        self.calls: list[tuple[str, str]] = []
        self.good_keys = {"good-key": "good-secret"}
        self.kiwoom_account = "1234567811"
        self.kis_accounts = {"87654321"}
        self.down = False
        self.revoked: set[str] = set()
        self.issued = 0
        # Kiwoom order rows by day (YYYYMMDD) and realized-profit rows, in the broker's own field names.
        self.orders: dict[str, list[dict]] = {}
        self.realized: list[dict] = []
        self.cash_flows: list[dict] = []
        # KIS order rows by day (YYYYMMDD) and realized-profit rows, in the broker's own field names.
        self.kis_orders: dict[str, list[dict]] = {}
        self.kis_realized: list[dict] = []
        self.kis_no_buying_power = False
        # The next this many KIS account calls are refused as "too many calls a second".
        self.kis_busy = 0
        # How KIS answers an order: accept, reject, lost (taken, but the answer never arrives), timeout (never taken).
        # KIS supply ranking rows by (market code, who), in the broker's own field names.
        self.supply: dict[tuple[str, str], list[dict]] = {}
        self.market: dict[str, list[tuple[str, float]]] = {}
        self.market_investors: dict[str, list[tuple[str, int, int]]] = {}
        self.night: tuple[str, float, float] | None = None
        self.public_offers: list[dict] = []
        self.themes: dict[str, tuple[str, float, list[tuple]]] = {}
        self.broken_themes: set[str] = set()
        self.order_mode = "accept"
        self.order_day = ""  # YYYYMMDD the placed orders are listed under
        self.placed: list[dict] = []
        # Kiwoom stock list rows (ka10099) by market code: "0" KOSPI, "10" KOSDAQ.
        self.stocks: dict[str, list[dict]] = {
            "0": [{"code": "005930", "name": "삼성전자", "auditInfo": "정상", "state": "증거금20%|담보대출|신용가능", "orderWarning": "0"},
                  {"code": "005380", "name": "현대차", "auditInfo": "정상", "state": "증거금20%", "orderWarning": "0"},
                  {"code": "000660", "name": "SK하이닉스", "auditInfo": "투자주의", "state": "증거금30%", "orderWarning": "0"}],
            "10": [{"code": "023440", "name": "제이스코홀딩스", "auditInfo": "거래정지", "state": "관리종목", "orderWarning": "0"},
                   {"code": "036630", "name": "세종텔레콤", "auditInfo": "정상", "state": "증거금100%", "orderWarning": "2"}],
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        return self.kiwoom(request) if "kiwoom" in request.url.host else self.kis(request)

    def _token_ok(self, request: httpx.Request) -> bool:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        return token.startswith("token-") and token not in self.revoked

    def kiwoom(self, request: httpx.Request) -> httpx.Response:
        body = httpx.Request("POST", "http://x", content=request.content).read()
        import json

        data = json.loads(body or b"{}")
        if request.url.path == "/oauth2/token":
            self.calls.append(("kiwoom", "token"))
            if self.good_keys.get(data.get("appkey")) != data.get("secretkey"):
                return httpx.Response(200, json={"return_code": 3, "return_msg": "인증에 실패했습니다[8030:appkey 또는 secretkey가 유효하지 않습니다]"})
            self.issued += 1
            return httpx.Response(200, json={"expires_dt": "20991231235959", "token_type": "bearer", "token": f"token-{self.issued}", "return_code": 0, "return_msg": "정상적으로 처리되었습니다"})
        api = request.headers.get("api-id")
        self.calls.append(("kiwoom", api))
        if not self._token_ok(request):
            return httpx.Response(200, json={"return_code": 3, "return_msg": "인증에 실패했습니다[8005:Token이 유효하지 않습니다]"})
        if api == "ka00001":
            return httpx.Response(200, json={"acctNo": self.kiwoom_account, "return_code": 0, "return_msg": "정상적으로 처리되었습니다"})
        if api == "kt00001":
            return httpx.Response(200, json={"entr": "000000000017534", "d2_entra": "000000002400000", "ord_alow_amt": "000000002350000", "return_code": 0})
        if api == "kt00018":
            row = lambda code, name, qty, cost, price: {"stk_cd": code, "stk_nm": name, "evltv_prft": f"{(price - cost) * qty:+016d}".replace("+", "0"), "prft_rt": "1.00",
                                                         "pur_pric": f"{cost:015d}", "rmnd_qty": f"{qty:015d}", "trde_able_qty": f"{qty:015d}", "cur_prc": f"{price:012d}", "evlt_amt": f"{price * qty:015d}"}
            if request.headers.get("cont-yn") == "Y":
                return httpx.Response(200, json={"acnt_evlt_remn_indv_tot": [row("A000660", "SK하이닉스", 8, 234000, 245000)], "return_code": 0})
            rows = [row("A005930", "삼성전자", 20, 81500, 84500), row("A005930", "삼성전자", 4, 81500, 84500), row("A005380", "현대차", 5, 221000, 218000), row("A999999", "매도한종목", 0, 1000, 1000)]
            return httpx.Response(200, headers={"cont-yn": "Y", "next-key": "page2"},
                                  json={"tot_evlt_amt": "000000005078000", "prsm_dpst_aset_amt": "000000007478000", "acnt_evlt_remn_indv_tot": rows, "return_code": 0})
        if request.url.path == "/api/dostk/ordr":
            # Orders. `self.order_mode` steers the answer as for KIS. Taken orders are listed by kt00007 under `self.order_day`.
            if api in ("kt10000", "kt10001"):
                if self.order_mode == "reject":
                    return httpx.Response(200, json={"return_code": 20, "return_msg": "[2000](855056:매수증거금이 부족합니다. 주문가능금액을 확인하세요.)"})
                if self.order_mode == "timeout":
                    raise httpx.ReadTimeout("no answer")
                number = f"{len(self.placed) + 1:07d}"
                row = {"ord_no": number, "stk_cd": "A" + data["stk_cd"], "stk_nm": "삼성전자", "io_tp_nm": "현금매수" if api == "kt10000" else "현금매도", "trde_tp": "보통", "ord_tm": "10:00:00",
                       "ord_qty": data["ord_qty"], "ord_uv": data["ord_uv"], "cntr_qty": "0", "cntr_uv": "0", "ord_remnq": data["ord_qty"], "mdfy_cncl": "", "comm_ord_tp": "REST API",
                       "dmst_stex_tp": data["dmst_stex_tp"]}
                self.placed.append(row)
                self.orders.setdefault(self.order_day, []).append(row)
                if self.order_mode == "lost":
                    raise httpx.ReadTimeout("answer lost")
                return httpx.Response(200, json={"ord_no": number, "dmst_stex_tp": data["dmst_stex_tp"], "return_code": 0, "return_msg": "주문이 완료되었습니다."})
            if api == "kt10003":
                row = next(r for r in self.placed if r["ord_no"] == data["orig_ord_no"] and r["stk_cd"] == "A" + data["stk_cd"])
                row["ord_remnq"], row["mdfy_cncl"] = "0", "취소"
                return httpx.Response(200, json={"ord_no": "9" + data["orig_ord_no"][1:], "base_orig_ord_no": data["orig_ord_no"], "cncl_qty": row["ord_qty"], "return_code": 0, "return_msg": "취소주문이 완료되었습니다."})
        if api == "kt00007":
            rows = self.orders.get(data.get("ord_dt"), [])
            return httpx.Response(200, json={"acnt_ord_cntr_prps_dtl": rows, "return_code": 0})
        if api == "kt00015":
            return httpx.Response(200, json={"trst_ovrl_trde_prps_array": [r for r in self.cash_flows if data["strt_dt"] <= r["trde_dt"] <= data["end_dt"]], "return_code": 0})
        if api == "ka10073":
            return httpx.Response(200, json={"dt_stk_rlzt_pl": [r for r in self.realized if data["strt_dt"] <= r["dt"] <= data["end_dt"]], "return_code": 0})
        if api == "ka10080" and request.url.path == "/api/dostk/chart":
            # One-minute bars of a stock, newest first. `self.kiwoom_bars[symbol]` holds (HHMM, open, high, low, close, volume) of the asked day.
            day = data.get("base_dt")
            rows = [{"cntr_tm": f"{day}{clock}00", "open_pric": f"+{o}", "high_pric": f"+{h}", "low_pric": f"-{low}", "cur_prc": f"-{c}", "trde_qty": str(v)}
                    for clock, o, h, low, c, v in sorted(self.kiwoom_bars.get(data.get("stk_cd"), []), reverse=True)]
            return httpx.Response(200, json={"stk_min_pole_chart_qry": rows, "return_code": 0})
        if api == "ka10064" and request.url.path == "/api/dostk/chart":
            # Intraday net buying by kind of investor, in million won. `self.intraday_investors[symbol]` holds (HHMMSS, foreign, institution).
            rows = [{"tm": "090000", "frgnr_invsr": "0", "orgn": "0"}] + [{"tm": tm, "frgnr_invsr": str(f), "orgn": str(o), "invtrt": "1", "insrnc": "0", "bank": "0", "penfnd_etc": "2", "etc_corp": "-3", "natn": "0"}
                                                                        for tm, f, o in self.intraday_investors.get(data.get("stk_cd"), [])]
            return httpx.Response(200, json={"return_code": 0, "opmr_invsr_trde_chart": rows})
        if api == "ka10095" and request.url.path == "/api/dostk/stkinfo":
            return httpx.Response(200, json={"return_code": 0, "atn_stk_infr": [{"stk_cd": s, "stk_nm": "종목" + s, "cur_prc": f"+{self.prices[s][0]}", "high_pric": f"+{self.prices[s][1]}"}
                                                                                 for s in str(data.get("stk_cd", "")).split("|") if s in self.prices]})
        if request.url.path == "/api/dostk/thme":
            # `self.themes[code]` is (name, change of the day, [(stock code, name, price, volume)]). A code in `self.broken_themes` fails.
            if api == "ka90001":
                return httpx.Response(200, json={"return_code": 0, "thema_grp": [{"thema_grp_cd": code, "thema_nm": name, "stk_num": str(len(stocks)), "rising_stk_num": "1", "fall_stk_num": "0", "flu_rt": f"+{change}",
                                                                                 "dt_prft_rt": "+1.5", "main_stk": ", ".join(s[1] for s in stocks[:2])} for code, (name, change, stocks) in self.themes.items()]})
            if api == "ka90002":
                if data.get("thema_grp_cd") in self.broken_themes:
                    return httpx.Response(200, json={"return_code": 5, "return_msg": "조회 실패"})
                return httpx.Response(200, json={"return_code": 0, "thema_comp_stk": [{"stk_cd": code, "stk_nm": name, "cur_prc": f"+{price}", "acc_trde_qty": str(volume), "flu_rt": "-1.25"}
                                                                                     for code, name, price, volume in self.themes[data["thema_grp_cd"]][2]]})
        if api == "ka10099":
            return httpx.Response(200, json={"list": self.stocks.get(data.get("mrkt_tp"), []), "return_code": 0}) if request.url.path == "/api/dostk/stkinfo" else httpx.Response(404, json={})
        return httpx.Response(404, json={})

    def kis(self, request: httpx.Request) -> httpx.Response:
        import json

        if request.url.path == "/oauth2/tokenP":
            self.calls.append(("kis", "token"))
            data = json.loads(request.content)
            if self.good_keys.get(data.get("appkey")) != data.get("appsecret"):
                return httpx.Response(403, json={"error_description": "유효하지 않은 AppKey입니다.", "error_code": "EGW00103"})
            self.issued += 1
            return httpx.Response(200, json={"access_token": f"token-{self.issued}", "access_token_token_expired": "2099-12-31 23:59:59", "token_type": "Bearer", "expires_in": 86400})
        self.calls.append(("kis", request.headers.get("tr_id")))
        if request.headers.get("tr_id") == "HHPTJ04160200" and self._token_ok(request):
            # The per-stock estimate. `self.estimates[symbol]` holds (code of the time 1..5, foreign shares, institution shares).
            rows = [{"bsop_hour_gb": code, "frgn_fake_ntby_qty": f"{f:018d}", "orgn_fake_ntby_qty": f"{o:018d}", "sum_fake_ntby_qty": f"{f + o:018d}"}
                    for code, f, o in reversed(self.estimates.get(request.url.params["MKSC_SHRN_ISCD"], []))]
            return httpx.Response(200, json={"rt_cd": "0", "msg_cd": "MCA00000", "output2": rows})
        if request.headers.get("tr_id") == "FHPTJ04400000" and self._token_ok(request):
            key = (request.url.params["FID_INPUT_ISCD"], request.url.params["FID_ETC_CLS_CODE"])
            return httpx.Response(200, json={"rt_cd": "0", "output": self.supply.get(key, [])})
        tr_id, asked = request.headers.get("tr_id"), request.url.params
        # Market series: `self.market[code]` holds (YYYYMMDD, close) pairs, `self.market_investors[code]` rows of net buying, `self.night` the night futures.
        if tr_id in ("FHKUP03500100", "FHKST03030100") and self._token_ok(request):
            field = "bstp_nmix_prpr" if tr_id == "FHKUP03500100" else "ovrs_nmix_prpr"
            rows = [{"stck_bsop_date": d, field: str(c)} for d, c in self.market.get(asked["FID_INPUT_ISCD"], []) if asked["FID_INPUT_DATE_1"] <= d <= asked["FID_INPUT_DATE_2"]]
            return httpx.Response(200, json={"rt_cd": "0", "output1": {}, "output2": sorted(rows, key=lambda r: r["stck_bsop_date"], reverse=True)})
        if tr_id == "FHKIF03020100" and self._token_ok(request):
            day, price, change = self.night or ("", "", "")
            return httpx.Response(200, json={"rt_cd": "0", "output1": {"futs_prpr": str(price), "futs_prdy_ctrt": str(change)}, "output2": [{"stck_bsop_date": day}] if day else []})
        if tr_id == "HHKDB669108C0" and self._token_ok(request):
            # Public offerings: `self.public_offers` holds the depository's rows, asked by the first day of the subscription.
            return httpx.Response(200, json={"rt_cd": "0", "output1": [r for r in self.public_offers if asked["F_DT"] <= r["record_date"] <= asked["T_DT"]]})
        if tr_id == "FHPTJ04040000" and self._token_ok(request):
            return httpx.Response(200, json={"rt_cd": "0", "output": [{"stck_bsop_date": d, "frgn_ntby_tr_pbmn": str(f), "orgn_ntby_tr_pbmn": str(o), "prsn_ntby_tr_pbmn": str(-f - o)}
                                                                      for d, f, o in self.market_investors.get(asked["FID_INPUT_ISCD"], [])]})
        if request.headers.get("tr_id") == "FHKST11300006" and self._token_ok(request):
            asked = [value for key, value in request.url.params.items() if key.startswith("FID_INPUT_ISCD_")]
            return httpx.Response(200, json={"rt_cd": "0", "output": [{"inter_shrn_iscd": s, "inter_kor_isnm": "종목" + s, "inter2_prpr": str(self.prices[s][0]), "inter2_hgpr": str(self.prices[s][1])}
                                                                      for s in asked if s in self.prices]})
        if not self._token_ok(request):
            return httpx.Response(500, json={"rt_cd": "1", "msg_cd": "EGW00123", "msg1": "기간이 만료된 token 입니다."})
        if request.method == "GET" and request.url.params.get("CANO") not in self.kis_accounts:
            return httpx.Response(200, json={"rt_cd": "1", "msg_cd": "OPSQ2000", "msg1": "ERROR : INPUT INVALID_CHECK_ACNO"})
        if self.kis_busy:
            self.kis_busy -= 1
            return httpx.Response(500, json={"rt_cd": "1", "msg_cd": "EGW00215", "msg1": "원장에서 허용 가능한 초당 거래건수를 초과하였습니다."})
        if request.url.path.endswith("/order-cash"):
            body = json.loads(request.content)
            if self.order_mode == "reject":
                return httpx.Response(200, json={"rt_cd": "1", "msg_cd": "APBK0919", "msg1": "주문가능금액을 초과 했습니다"})
            if self.order_mode == "timeout":
                raise httpx.ReadTimeout("no answer")
            number = f"{len(self.placed) + 1:010d}"
            row = {"odno": number, "ord_gno_brno": "91252", "pdno": body["PDNO"], "prdt_name": "삼성전자", "sll_buy_dvsn_cd": "01" if "SLL_TYPE" in body else "02", "ord_dvsn_name": "지정가",
                   "ord_qty": body["ORD_QTY"], "ord_unpr": body["ORD_UNPR"], "ord_tmd": "100000", "tot_ccld_qty": "0", "avg_prvs": "0", "rmn_qty": body["ORD_QTY"], "cncl_yn": "N"}
            self.placed.append(row)
            self.kis_orders.setdefault(self.order_day, []).append(row)
            if self.order_mode == "lost":
                raise httpx.ReadTimeout("answer lost")
            return httpx.Response(200, json={"rt_cd": "0", "msg_cd": "APBK0013", "msg1": "주문 전송 완료 되었습니다.", "output": {"KRX_FWDG_ORD_ORGNO": "91252", "ODNO": number, "ORD_TMD": "100000"}})
        if request.url.path.endswith("/order-rvsecncl"):
            body = json.loads(request.content)
            row = next(r for r in self.placed if r["odno"] == body["ORGN_ODNO"])
            row["rmn_qty"], row["cncl_yn"] = "0", "Y"
            return httpx.Response(200, json={"rt_cd": "0", "msg_cd": "APBK0013", "msg1": "주문 전송 완료 되었습니다.", "output": {"KRX_FWDG_ORD_ORGNO": "91252", "ODNO": "9" + body["ORGN_ODNO"][1:], "ORD_TMD": "100100"}})
        tr, query = request.headers.get("tr_id"), request.url.params
        ok = {"rt_cd": "0", "msg_cd": "KIOK0510", "msg1": "조회가 완료되었습니다", "ctx_area_fk100": "", "ctx_area_nk100": ""}
        if tr in ("TTTC8908R", "VTTC8908R"):
            if self.kis_no_buying_power:
                return httpx.Response(200, json={"rt_cd": "1", "msg_cd": "APBK0952", "msg1": "주문가능금액을 조회할 수 없습니다."})
            return httpx.Response(200, json={**ok, "output": {"ord_psbl_cash": "1030000", "nrcvb_buy_amt": "1020000", "max_buy_amt": "2500000"}})
        if tr in ("TTTC0081R", "VTTC0081R"):
            return httpx.Response(200, json={**ok, "output1": self.kis_orders.get(query.get("INQR_STRT_DT"), []), "output2": {}})
        if tr == "TTTC8715R":
            return httpx.Response(200, json={**ok, "output1": [r for r in self.kis_realized if query["INQR_STRT_DT"] <= r["trad_dt"] <= query["INQR_END_DT"]], "output2": {}})
        return httpx.Response(200, headers={"tr_cont": ""}, json={
            "rt_cd": "0", "msg_cd": "KIOK0510", "msg1": "조회가 완료되었습니다", "ctx_area_fk100": "", "ctx_area_nk100": "",
            "output1": [{"pdno": "035420", "prdt_name": "NAVER", "hldg_qty": "5", "ord_psbl_qty": "5", "pchs_avg_pric": "202000.0000", "prpr": "202000", "evlu_amt": "1010000", "evlu_pfls_amt": "0"},
                        {"pdno": "005930", "prdt_name": "삼성전자", "hldg_qty": "16", "ord_psbl_qty": "10", "pchs_avg_pric": "82750.0000", "prpr": "84500", "evlu_amt": "1352000", "evlu_pfls_amt": "28000"}],
            "output2": [{"dnca_tot_amt": "1100000", "prvs_rcdl_excc_amt": "1026000", "tot_evlu_amt": "3388000", "scts_evlu_amt": "2362000"}]})


@pytest.fixture
def fake():
    fake = FakeBrokers()
    brokers.transport = httpx.MockTransport(fake)
    brokers.Kiwoom.PAUSE = brokers.Kiwoom.MARKET_PAUSE = 0
    brokers.Kis.PAUSE = {"real": 0, "paper": 0}
    brokers.Kis.BUSY_WAITS = (0, 0)
    sync.STOCK_LIST_MIN = 1
    # Elasticsearch is answered here too: the newest bar of each symbol in fake.closes, as (close, time).
    fake.closes = {}
    bars.transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"aggregations": {"by": {"buckets": [
        {"key": symbol, "last": {"hits": {"hits": [{"_source": {"close": close, "@timestamp": at}}]}}} for symbol, (close, at) in fake.closes.items()]}}}))
    yield fake
    brokers.transport = None
    bars.transport = None


@pytest.fixture
def client(fake):
    assert "test" in str(engine().url.database), "tests must run on the test database"
    Base.metadata.drop_all(engine())
    Base.metadata.create_all(engine())
    throttle.failures.clear()
    with TestClient(app, base_url="http://testserver") as c:
        yield c
    Base.metadata.drop_all(engine())


@pytest.fixture
def signed_in(client):
    assert client.post("/api/users", json={"username": "investor", "password": "long-enough-password"}).status_code == 201
    return client
