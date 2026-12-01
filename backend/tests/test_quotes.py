"""Quotes are read through every connected account in turn, whichever broker it is at."""
from datetime import date

from app.brokers import BrokerError
from app.db import session_factory
from app.market import feed
from tests.test_accounts import KIS, KIWOOM


def test_kiwoom_reads_minute_bars_and_many_prices(signed_in, fake):
    signed_in.post("/api/accounts", json=KIWOOM)
    fake.kiwoom_bars = {"005930": [("0900", 100, 110, 95, 105, 10), ("0901", 105, 120, 105, 118, 20), ("0902", 118, 119, 117, 117, 5)]}
    fake.prices = {"005930": (117, 120), "000660": (50, 55)}
    with session_factory()() as db:
        api, token = feed.quote_api(db)
        assert api.name == "kiwoom"
        # Prices come with a sign that says up or down. The sign is dropped.
        assert feed.day_of(api, token, "005930", date(2026, 11, 30)) == [("20261130", "0900", 100.0, 110.0, 95.0, 105.0, 10), ("20261130", "0901", 105.0, 120.0, 105.0, 118.0, 20),
                                                                      ("20261130", "0902", 118.0, 119.0, 117.0, 117.0, 5)]
        assert [bar[1] for bar in api.day_bars(token, "005930", date(2026, 11, 30), "090100")] == ["0900", "0901"]
        assert api.prices(token, ["005930", "000660", "999999"]) == {"005930": {"price": 117.0, "high": 120.0, "name": "종목005930"}, "000660": {"price": 50.0, "high": 55.0, "name": "종목000660"}}


def test_calls_go_to_each_account_in_turn_and_fail_over(signed_in, fake):
    signed_in.post("/api/accounts", json=KIWOOM)
    signed_in.post("/api/accounts", json=KIS)
    fake.prices = {f"{n:06d}": (100 + n, 200 + n) for n in range(1, 9)}
    with session_factory()() as db:
        pool = feed.Quotes(db, "prices")
        assert sorted(api.name for api, _ in pool.members) == ["kis", "kiwoom"]
        # Calls that only KIS can answer never go to Kiwoom.
        assert [api.name for api, _ in feed.Quotes(db, "trading_days").members] == ["kis"]
        assert {pool.pick()[0].name for _ in range(2)} == {"kis", "kiwoom"}
        fake.calls.clear()
        found = feed.prices(db, sorted(fake.prices))
        assert len(found) == 8
        # Half of the stocks went to each broker.
        asked = [call for call in fake.calls if call in (("kiwoom", "ka10095"), ("kis", "FHKST11300006"))]
        assert sorted(asked) == [("kis", "FHKST11300006"), ("kiwoom", "ka10095")]
        # A broker that fails hands its part to the other one. When every one fails the failure is raised.
        seen = []

        def ask(api, token):
            seen.append(api.name)
            if api.name == seen[0]:
                raise BrokerError("broker_unavailable", "down", retryable=True)
            return api.name

        assert pool.call(ask) == seen[1] and len(seen) == 2
        try:
            pool.call(lambda api, token: (_ for _ in ()).throw(BrokerError("broker_unavailable", "down")))
            assert False
        except BrokerError:
            pass
