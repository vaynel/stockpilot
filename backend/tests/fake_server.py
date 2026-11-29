"""The API on the test database with fake brokers, for trying the web screens without real keys.

    TEST_DATABASE_URL=... python -m tests.fake_server   (listens on 127.0.0.1:8001)

Keys that work: app key "good-key", secret "good-secret". KIS account 87654321-01.
"""
import os

os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

import httpx
import uvicorn

from app import brokers
from app.db import Base, engine
from app.main import app
from tests.conftest import FakeBrokers

if __name__ == "__main__":
    assert "test" in str(engine().url.database)
    Base.metadata.drop_all(engine())
    Base.metadata.create_all(engine())
    brokers.transport = httpx.MockTransport(FakeBrokers())
    uvicorn.run(app, host="127.0.0.1", port=8001, log_level="warning")
