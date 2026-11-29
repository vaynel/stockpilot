from decimal import Decimal

from sqlalchemy import select, text

from app.db import engine, session_factory
from app.models import Account, AccountCredential, AuditEvent
from app.security import decrypt_json

KIWOOM = {"broker": "kiwoom", "account_alias": "키움 주계좌", "app_key": "good-key", "app_secret": "good-secret"}
KIS = {"broker": "kis", "account_alias": "한투 계좌", "account_number": "87654321-01", "app_key": "good-key", "app_secret": "good-secret"}


def test_accounts_need_a_session(client):
    assert client.get("/api/accounts").status_code == 401
    assert client.post("/api/accounts", json=KIWOOM).status_code == 401


def test_connect_kiwoom_account_and_read_balance(signed_in, fake):
    assert signed_in.get("/api/accounts").json() == {"accounts": []}
    made = signed_in.post("/api/accounts", json=KIWOOM)
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["connection_status"] == "connected" and body["sync_status"] == "succeeded"
    assert body["account_number_masked"] == "••••5678" and body["masked_key"] == "••••-key"
    assert Decimal(body["cash_krw"]) == 2_400_000 and Decimal(body["buying_power_krw"]) == 2_350_000 and Decimal(body["equity_krw"]) == 7_478_000
    by_symbol = {p["symbol"]: p for p in body["positions"]}
    # Two rows of one symbol become one, the second page is read, and a sold-out row is left out.
    assert set(by_symbol) == {"005930", "005380", "000660"}
    assert by_symbol["005930"]["position_qty"] == 24 and Decimal(by_symbol["005930"]["value_krw"]) == 24 * 84500
    assert Decimal(by_symbol["005380"]["valuation_pnl_krw"]) == -15000
    # The key and the secret never come back.
    assert "good-secret" not in made.text and "good-key" not in made.text
    assert [a["account_alias"] for a in signed_in.get("/api/accounts").json()["accounts"]] == ["키움 주계좌"]


def test_key_is_stored_encrypted(signed_in):
    signed_in.post("/api/accounts", json=KIWOOM)
    with engine().connect() as raw:
        dump = " ".join(str(row) for table in ("accounts", "account_credentials", "broker_tokens", "audit_events") for row in raw.execute(text(f"select * from {table}")))
        blobs = [bytes(row[0]) for row in raw.execute(text("select secret_ciphertext from account_credentials union all select token_ciphertext from broker_tokens"))]
    for secret in ("good-secret", "good-key", "1234567811", "12345678", "token-1"):
        assert secret not in dump and all(secret.encode() not in blob for blob in blobs)
    with session_factory()() as db:
        assert decrypt_json(db.scalar(select(AccountCredential)).secret_ciphertext) == {"app_key": "good-key", "app_secret": "good-secret", "account_number": "1234567811"}


def test_wrong_key_stores_nothing(signed_in):
    refused = signed_in.post("/api/accounts", json={**KIWOOM, "app_secret": "bad"})
    assert refused.status_code == 422 and refused.json()["code"] == "broker_auth_failed" and refused.json()["field"] == "app_key"
    with session_factory()() as db:
        assert db.scalar(select(Account)) is None
        assert [(e.action, e.outcome, e.reason_code) for e in db.scalars(select(AuditEvent).where(AuditEvent.action == "account.connect"))] == [("account.connect", "failed", "broker_auth_failed")]


def test_kiwoom_key_of_another_account_is_a_mismatch(signed_in):
    refused = signed_in.post("/api/accounts", json={**KIWOOM, "account_number": "99999999"})
    assert refused.status_code == 422 and refused.json()["code"] == "account_mismatch" and refused.json()["field"] == "account_number"
    assert signed_in.post("/api/accounts", json={**KIWOOM, "account_number": "1234-5678"}).status_code == 201


def test_same_account_cannot_be_added_twice(signed_in):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    again = signed_in.post("/api/accounts", json={**KIWOOM, "account_alias": "다시"})
    assert again.status_code == 409 and again.json()["code"] == "account_already_connected"
    assert len(signed_in.get("/api/accounts").json()["accounts"]) == 1


def test_connect_kis_account(signed_in):
    assert signed_in.post("/api/accounts", json={**KIS, "account_number": ""}).json()["code"] == "invalid_account_number"
    assert signed_in.post("/api/accounts", json={**KIS, "account_number": "11112222-01"}).json()["code"] == "account_mismatch"
    made = signed_in.post("/api/accounts", json=KIS)
    assert made.status_code == 201, made.text
    body = made.json()
    assert Decimal(body["cash_krw"]) == 1_026_000 and Decimal(body["equity_krw"]) == 3_388_000
    # Buying power comes from a call of its own: cash that buys without credit.
    assert Decimal(body["buying_power_krw"]) == 1_020_000
    assert {p["symbol"]: (p["position_qty"], p["sellable_qty"]) for p in body["positions"]} == {"035420": (5, 5), "005930": (16, 10)}


def test_portfolio_adds_up_accounts(signed_in, fake):
    kiwoom = signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]
    kis = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    whole = signed_in.get("/api/portfolio").json()
    assert Decimal(whole["cash_krw"]) == 3_426_000 and Decimal(whole["equity_krw"]) == 7_478_000 + 3_388_000
    assert Decimal(whole["buying_power_krw"]) == 2_350_000 + 1_020_000
    # One account does not know its buying power, so the total is unknown too.
    fake.kis_no_buying_power = True
    signed_in.post(f"/api/accounts/{kis}/sync-runs")
    assert signed_in.get("/api/portfolio").json()["buying_power_krw"] is None
    samsung = next(p for p in whole["positions"] if p["symbol"] == "005930")
    assert samsung["position_qty"] == 40 and len(samsung["lots"]) == 2
    assert Decimal(samsung["avg_price_krw"]) == Decimal(24 * 81500 + 16 * 82750) / 40
    assert [Decimal(p["value_krw"]) for p in whole["positions"]] == sorted((Decimal(p["value_krw"]) for p in whole["positions"]), reverse=True)
    one = signed_in.get("/api/portfolio", params={"account_ids": [kiwoom]}).json()
    assert Decimal(one["cash_krw"]) == 2_400_000 and Decimal(one["buying_power_krw"]) == 2_350_000
    assert signed_in.get("/api/portfolio", params={"account_ids": ["999"]}).status_code == 404


def test_sync_reuses_the_token_and_keeps_the_last_balance_on_failure(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()
    path = f"/api/accounts/{account['account_id']}"
    assert signed_in.post(path + "/sync-runs").status_code == 200
    assert fake.calls.count(("kiwoom", "token")) == 1
    fake.down = True
    failed = signed_in.post(path + "/sync-runs")
    assert failed.status_code == 503 and failed.json() == {"code": "broker_unavailable", "field": None, "retryable": True, "detail": "ConnectError"}
    kept = signed_in.get(path).json()
    # A broker outage is not a broken key: the connection stays, the failure shows, and the last balance is still there.
    assert kept["sync_status"] == "failed" and kept["sync_error"] == "broker_unavailable" and kept["connection_status"] == "connected"
    assert Decimal(kept["cash_krw"]) == 2_400_000 and kept["last_successful_sync_at"]
    fake.down = False
    assert signed_in.post(path + "/connection-checks").json()["connection_status"] == "connected"
    assert signed_in.get(path).json()["sync_status"] == "succeeded"


def test_revoked_token_is_replaced_once(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()
    fake.revoked.add("token-1")
    assert signed_in.post(f"/api/accounts/{account['account_id']}/sync-runs").status_code == 200
    assert fake.calls.count(("kiwoom", "token")) == 2
    # A key the broker no longer accepts marks the connection as failed.
    fake.good_keys.clear()
    fake.revoked.add("token-2")
    refused = signed_in.post(f"/api/accounts/{account['account_id']}/sync-runs")
    assert refused.status_code == 422 and refused.json()["code"] == "broker_auth_failed"
    assert signed_in.get(f"/api/accounts/{account['account_id']}").json()["connection_status"] == "check_failed"


def test_replace_key_keeps_old_connection_when_new_key_fails(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()
    path = f"/api/accounts/{account['account_id']}/credentials/current"
    assert signed_in.put(path, json={"app_key": "new-key", "app_secret": "nope"}).json()["code"] == "broker_auth_failed"
    fake.good_keys["other-key"] = "other-secret"
    fake.kiwoom_account = "5555666611"
    assert signed_in.put(path, json={"app_key": "other-key", "app_secret": "other-secret"}).json()["code"] == "account_mismatch"
    assert signed_in.get(f"/api/accounts/{account['account_id']}").json()["masked_key"] == "••••-key"
    fake.kiwoom_account = "1234567811"
    fake.good_keys["new-key-9999"] = "new-secret"
    replaced = signed_in.put(path, json={"app_key": "new-key-9999", "app_secret": "new-secret"})
    assert replaced.status_code == 200 and replaced.json()["masked_key"] == "••••9999"
    with session_factory()() as db:
        assert decrypt_json(db.scalar(select(AccountCredential)).secret_ciphertext)["app_key"] == "new-key-9999"


def test_disconnect_then_remove(signed_in):
    account = signed_in.post("/api/accounts", json=KIS).json()
    path = f"/api/accounts/{account['account_id']}"
    assert signed_in.delete(path).json()["code"] == "account_still_connected"
    assert signed_in.delete(path + "/credentials/current").json() == {"connection_status": "disconnected", "needs_reconciliation": False}
    after = signed_in.get(path).json()
    # The last balance stays readable after the key is gone.
    assert after["connection_status"] == "disconnected" and after["masked_key"] is None and Decimal(after["cash_krw"]) == 1_026_000
    assert signed_in.post(path + "/sync-runs").json()["code"] == "account_disconnected"
    with session_factory()() as db:
        assert db.scalar(select(AccountCredential)) is None
    assert signed_in.delete(path).status_code == 204
    assert signed_in.get(path).status_code == 404 and signed_in.get("/api/accounts").json() == {"accounts": []}


def test_another_user_cannot_reach_the_account(signed_in, monkeypatch):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()
    signed_in.delete("/api/sessions/current")
    monkeypatch.setenv("SIGNUP_MODE", "open")
    from app.config import settings

    settings.cache_clear()
    try:
        assert signed_in.post("/api/users", json={"username": "second", "password": "long-enough-password"}).status_code == 201
    finally:
        monkeypatch.setenv("SIGNUP_MODE", "first_user")
        settings.cache_clear()
    path = f"/api/accounts/{account['account_id']}"
    assert signed_in.get("/api/accounts").json() == {"accounts": []}
    for response in (signed_in.get(path), signed_in.post(path + "/sync-runs"), signed_in.delete(path + "/credentials/current"),
                     signed_in.put(path + "/credentials/current", json={"app_key": "good-key", "app_secret": "good-secret"}),
                     signed_in.get("/api/portfolio", params={"account_ids": [account["account_id"]]})):
        assert response.status_code == 404 and response.json()["code"] == "account_not_found"
    assert signed_in.get("/api/portfolio").json()["positions"] == []


def test_each_sync_keeps_one_closing_row_per_day(signed_in):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()
    signed_in.post(f"/api/accounts/{account['account_id']}/sync-runs")
    with engine().connect() as raw:
        assert raw.execute(text("select count(*), sum(equity_krw) from account_daily")).one() == (1, Decimal(7_478_000))
        assert raw.execute(text("select count(*), sum(position_qty) from position_daily")).one() == (3, 37)


def kiwoom_order(no, name, kind, qty, price, filled, cancel=""):
    return {"ord_no": no, "ord_tm": "10:33:33", "ord_uv": f"{price:010d}", "stk_cd": "A005930", "stk_nm": name, "cntr_uv": f"{price if filled else 0:010d}", "ord_qty": f"{qty:010d}",
            "trde_tp": "지정가", "cntr_qty": f"{filled:010d}", "io_tp_nm": kind, "mdfy_cncl": cancel, "ord_remnq": f"{0 if cancel else qty - filled:010d}", "comm_ord_tp": "영웅문S#", "dmst_stex_tp": "SOR"}


def test_sync_collects_orders_and_realized_profit_without_duplicates(signed_in, fake):
    from datetime import datetime, timedelta, timezone

    kst = timezone(timedelta(hours=9))
    today = datetime.now(kst).date()
    # The last weekday, so the test also runs on a weekend.
    day = today - timedelta(days=max(0, today.weekday() - 4))
    key = day.strftime("%Y%m%d")
    account = signed_in.post("/api/accounts", json=KIWOOM).json()
    fake.orders[key] = [kiwoom_order("0000001", "삼성전자", "현금매수", 10, 80000, 10), kiwoom_order("0000002", "삼성전자", "현금매도 K", 10, 82000, 4),
                        kiwoom_order("0000003", "삼성전자", "현금매수", 5, 70000, 0, "취소확인"), kiwoom_order("0000004", "삼성전자", "현금매수", 5, 70000, 0)]
    fake.realized = [{"dt": key, "stk_cd": "005930", "stk_nm": "삼성전자", "cntr_qty": "4", "buy_uv": "80000", "cntr_pric": "82000", "tdy_sel_pl": "7200", "pl_rt": "2.25", "tdy_trde_cmsn": "100", "tdy_trde_tax": "700"}]
    path = f"/api/accounts/{account['account_id']}/sync-runs"
    assert signed_in.post(path).status_code == 200
    # The fourth order fills between two syncs. The same order and its fill are updated, not added again.
    fake.orders[key][3] = kiwoom_order("0000004", "삼성전자", "현금매수", 5, 70000, 5)
    assert signed_in.post(path).status_code == 200
    with engine().connect() as raw:
        orders = raw.execute(text("select broker_order_no, side, status, source, origin, filled_qty from orders order by 1")).all()
        open_status = "accepted" if day == today else "expired"
        assert orders == [("0000001", "buy", "filled", "personal", "broker", 10), ("0000002", "sell", "partially_filled", "personal", "broker", 4),
                          ("0000003", "buy", "cancelled", "personal", "broker", 0), ("0000004", "buy", "filled", "personal", "broker", 5)], open_status
        assert raw.execute(text("select count(*), sum(qty), sum(amount_krw) from fills")).one() == (3, 19, Decimal(10 * 80000 + 4 * 82000 + 5 * 70000))
        assert raw.execute(text("select count(*), sum(net_pnl_krw), sum(gross_pnl_krw), min(method) from realized_matches")).one() == (1, Decimal(7200), Decimal(8000), "unknown")
