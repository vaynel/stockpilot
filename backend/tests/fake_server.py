"""The API on the test database with fake brokers, for trying the web screens without real keys.

    TEST_DATABASE_URL=... python -m tests.fake_server   (listens on 127.0.0.1:8001)

Keys that work: app key "good-key", secret "good-secret". KIS account 87654321-01.
"""
import os

os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
# This server is reached over plain HTTP, which would not send back a cookie marked Secure.
os.environ["COOKIE_SECURE"] = "false"

import httpx
import uvicorn

from app import brokers, sync
from app.db import Base, engine
from app.main import app
from tests.conftest import FakeBrokers

if __name__ == "__main__":
    assert "test" in str(engine().url.database)
    Base.metadata.drop_all(engine())
    Base.metadata.create_all(engine())
    fake = FakeBrokers()
    # Orders and realized profit of the last weekdays, so the order history and the dashboard have something to show.
    from datetime import datetime, timedelta, timezone

    from tests.test_accounts import kiwoom_order

    day = datetime.now(timezone(timedelta(hours=9))).date()
    for n in range(1, 8):
        if day.weekday() < 5:
            key = day.strftime("%Y%m%d")
            fake.orders[key] = [kiwoom_order(f"00000{n}1", "삼성전자", "현금매수", 10, 80000 + n * 100, 10), kiwoom_order(f"00000{n}2", "삼성전자", "현금매도", 4, 82000, 4),
                                kiwoom_order(f"00000{n}3", "삼성전자", "현금매수", 5, 70000, 0, "취소확인")]
            fake.realized.append({"dt": key, "stk_cd": "005930", "stk_nm": "삼성전자", "cntr_qty": "4", "buy_uv": "80000", "cntr_pric": "82000",
                                  "tdy_sel_pl": str(7200 * (-1 if n % 3 == 0 else 1) * n), "pl_rt": "2.25", "tdy_trde_cmsn": "100", "tdy_trde_tax": "700"})
        day -= timedelta(days=1)
    brokers.Kiwoom.PAUSE = brokers.Kiwoom.MARKET_PAUSE = 0
    brokers.Kis.PAUSE = {"real": 0, "paper": 0}
    brokers.Kis.BUSY_WAITS = (0, 0)
    sync.STOCK_LIST_MIN = 1
    brokers.transport = httpx.MockTransport(fake)
    uvicorn.run(app, host="127.0.0.1", port=8001, log_level="warning")
