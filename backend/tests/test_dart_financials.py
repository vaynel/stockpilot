"""The research collector uses the test database and an in-memory DART transport."""
import logging
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app import external
from app.db import session_factory
from app.market import dart_financials as dart
from app.market import disclosures, market_daily
from app.models import DartCorp, DartFinancial, DartFinancialCheck, DartFinancialDay, DartShare, Stock

DAY = date(2026, 12, 22)
ORIGINAL = "20160331000001"
CORRECTION = "20160502000002"


@pytest.fixture
def fake_dart(client, monkeypatch):
    state = dict(calls=[], replies=[], day=DAY, waits=[])

    def answer(request):
        params = request.url.params
        state["calls"].append((request.url.path, params["corp_code"], params["bsns_year"], params["reprt_code"]))
        reply = state["replies"].pop(0)
        if reply == "timeout":
            raise httpx.ConnectTimeout("no answer")
        if isinstance(reply, str):
            return httpx.Response(200, json={"status": reply, "message": "ignored"})
        return httpx.Response(200, json={"status": "000", "list": reply})

    monkeypatch.setattr(external, "transport", httpx.MockTransport(answer))
    monkeypatch.setattr(disclosures, "any_key", lambda db: "unused")
    monkeypatch.setattr(market_daily, "_holdout", lambda: {"999999"})
    monkeypatch.setattr(dart, "_today", lambda: state["day"])
    monkeypatch.setattr(dart.time, "sleep", state["waits"].append)
    return state


def seed(db, count=1):
    for i in range(1, count + 1):
        db.add(DartCorp(symbol=f"{i:06d}", corp_code=f"{i:08d}", corp_name="회사"))
    db.add(Stock(symbol="000001", name="상장폐지", market="KOSPI", is_trading=False))
    db.add(DartCorp(symbol="999999", corp_code="99999999", corp_name="제외"))
    db.add(DartCorp(symbol="999998", corp_code="99999999", corp_name="같은 회사"))
    db.commit()


def account(name="자본총계", amount="2,000", receipt=ORIGINAL, **extra):
    return {"stock_code": "000001", "rcept_no": receipt, "account_nm": name, "fs_div": "CFS",
            "thstrm_amount": amount, "currency": "KRW", **extra}


def test_100_at_a_time_annual_first_no_holdouts_and_no_repeat_of_empty_results(fake_dart, capsys):
    with session_factory()() as db:
        seed(db, 101)
        fake_dart["replies"] = [[account(), account(stock_code="999999")]] + ["013"] * 15
        args = dict(first=2015, last=2016, half=True, quarters=True)
        result = dart.collect(db, **args)
        assert "예상 16회" in capsys.readouterr().out
        assert (result["new"], result["saved"], result["missing"], result["013"]) == (1, 1, 99, 708)
        assert fake_dart["waits"] == [dart.INTERVAL] * 15
        assert fake_dart["calls"] == [
            ("/api/fnlttMultiAcnt.json", codes, year, report)
            for report in ("11011", "11012", "11013", "11014")
            for year in ("2015", "2016")
            for codes in (",".join(f"{i:08d}" for i in range(1, 101)), "00000101")
        ]
        assert db.scalar(select(DartFinancial)).corp_code == "00000001"
        assert dart.collect(db, **args)["calls"] == 0


def test_amounts_receipts_and_only_the_filing_known_before_the_trade(fake_dart):
    with session_factory()() as db:
        seed(db)
        fake_dart["replies"] = [[
            account("자산총계", " 3,100 "), account("부채총계", "1,100"), account(),
            account("매출액", "1,100.25", thstrm_add_amount="2,300", frmtrm_amount="123"),
            account("영업이익", "-120"), account("당기순이익(손실)", "(1,234)"),
            account("지배주주 순이익", "0"), account("자산총계", "", fs_div="OFS"),
            account("부채총계", "-", fs_div="OFS"), account("자본총계", 0, fs_div="OFS"),
            account(receipt=None), account(receipt="20160231000001"), account(receipt="20160331"),
            account(receipt="20160331abcdef"), account("기타"), account(bsns_year="2016"),
        ]]
        assert dart.collect(db, last=2015)["new"] == 10
        original = db.scalars(select(DartFinancial)).all()
        assert all(r.rcept_no == ORIGINAL and r.rcept_dt == date(2016, 3, 31) for r in original)
        values = {r.account: r.amount for r in original if r.fs_div == "CFS"}
        assert values == dict(assets=3100, liabilities=1100, equity=2000, revenue=Decimal("1100.25"),
                              operating_income=-120, net_income=-1234, owners_income=0)
        assert next(r for r in original if r.account == "revenue").ytd_amount == 2300
        assert {r.account: r.amount for r in original if r.fs_div == "OFS"} == dict(assets=None, liabilities=None, equity=0)

        fake_dart["day"] += timedelta(days=1)
        fake_dart["replies"] = [[account(), account(amount="2,100", receipt=CORRECTION)]]
        args = dict(last=2015, refresh_before=fake_dart["day"])
        assert dart.collect(db, **args)["new"] == 1
        assert dart.collect(db, **args)["calls"] == 0
        assert not db.scalars(dart.as_of(DartFinancial, date(2016, 3, 31))).all()
        before = db.scalars(dart.as_of(DartFinancial, date(2016, 5, 2))).all()
        assert len(before) == 10 and {r.rcept_no for r in before} == {ORIGINAL}
        after = db.scalars(dart.as_of(DartFinancial, date(2016, 5, 3))).one()
        assert (after.rcept_no, after.amount) == (CORRECTION, 2100)


def test_shares_by_class_and_receipt_and_skip_undated_rows(fake_dart):
    with session_factory()() as db:
        seed(db, 2)
        common = dict(corp_code="00000001", rcept_no=ORIGINAL, se="보통주", stlm_dt="2015-12-31",
                      istc_totqy="10,000", tesstk_co="100", distb_stock_co="9,900", isu_stock_totqy="100,000")
        preferred = dict(common, se="우선주", istc_totqy="200", tesstk_co="-", distb_stock_co="200")
        fake_dart["replies"] = [[common, preferred, dict(common, se="합계"), dict(common, se="비 고")],
                                [dict(common, corp_code="00000002", rcept_no="")]]
        result = dart.collect(db, shares=True, last=2015)
        assert (result["saved"], result["new"], result["skipped"]) == (1, 2, 1)
        assert fake_dart["calls"] == [("/api/stockTotqySttus.json", code, "2015", "11011")
                                      for code in ("00000001", "00000002")]
        shares = db.scalars(dart.as_of(DartShare, date(2016, 4, 1))).all()
        assert all(r.stlm_dt == date(2015, 12, 31) and r.symbol == "000001" for r in shares)
        assert {r.share_class: (r.issued, r.treasury, r.circulating) for r in shares} == {
            "보통주": (10000, 100, 9900), "우선주": (200, None, 200)}
        assert db.scalar(select(DartFinancialCheck.status).where(DartFinancialCheck.corp_code == "00000002")) == "skipped"


def test_limit_survives_restart_and_020_pauses_both_modes_until_tomorrow(fake_dart):
    reports = [account(stock_code=f"{i:06d}") for i in (1, 2, 3)]  # shares are asked for only where a report came
    fake_dart["replies"] = [reports, "013", "020", "013", "013"]
    args = dict(last=2015, daily_limit=2)
    with session_factory()() as db:
        seed(db, 3)
        assert dart.collect(db, **args)["calls"] == 1
        first = dart.collect(db, shares=True, **args)
        assert (first["stop"], first["remaining"]) == ("daily_limit", 2)
    with session_factory()() as db:
        assert dart.collect(db, shares=True, **args)["calls"] == 0
        assert db.get(DartFinancialDay, DAY).calls == 2
        fake_dart["day"] += timedelta(days=1)
        second = dart.collect(db, shares=True, **args)
        assert (second["stop"], second["remaining"]) == ("020", 2)
        assert db.get(DartFinancialDay, fake_dart["day"]).blocked
        assert dart.collect(db, first=2016, last=2016)["calls"] == 0
        fake_dart["day"] += timedelta(days=1)
        third = dart.collect(db, shares=True, **args)
        assert (third["stop"], third["remaining"], third["013"]) == ("complete", 0, 2)
        assert [c[1] for c in fake_dart["calls"][1:]] == ["00000001", "00000002", "00000002", "00000003"]


def test_refresh_after_013_resumes_with_changed_batches_and_includes_this_year(fake_dart):
    with session_factory()() as db:
        seed(db, 101)
        fake_dart["replies"] = ["013", "013"]
        assert dart.collect(db, first=DAY.year)["013"] == 101
        assert dart.collect(db, first=DAY.year)["calls"] == 0
        fake_dart["day"] += timedelta(days=1)
        args = dict(first=DAY.year, daily_limit=1, refresh_before=fake_dart["day"])
        fake_dart["replies"] = [[account(stock_code=f"{i:06d}", receipt="20261223000001", fs_div=fs)
                                 for i in range(1, 101) for fs in ("OFS", "CFS")]]
        assert dart.collect(db, **args)["new"] == 200
        db.add(DartCorp(symbol="000102", corp_code="00000102", corp_name="추가"))
        db.commit()
        fake_dart["day"] += timedelta(days=1)
        fake_dart["replies"] = ["013"]
        assert dart.collect(db, **args)["013"] == 2
        assert fake_dart["calls"][-1][1:] == ("00000101,00000102", str(DAY.year), "11011")


def test_failures_count_toward_quota_without_marking_done_or_logging_urls(fake_dart, caplog, capsys):
    caplog.set_level(logging.INFO, logger="httpx")
    with session_factory()() as db:
        seed(db)
        fake_dart["replies"] = ["timeout", "010", [], "013"]
        for error in ("service_unavailable", "010", "invalid_response"):
            assert dart.collect(db, last=2015)["stop"] == error
            assert db.scalar(select(DartFinancialCheck)) is None
        assert dart.collect(db, last=2015)["013"] == 1
        assert db.get(DartFinancialDay, DAY).calls == 4
        assert "crtfc_key" not in caplog.text + capsys.readouterr().out


def test_holdout_required_before_any_call(client, monkeypatch, tmp_path):
    monkeypatch.setattr(market_daily, "HOLDOUT_FILE", tmp_path / "absent")
    with session_factory()() as db:
        seed(db)
        with pytest.raises(market_daily.CollectionError):
            dart.collect(db)
        assert db.scalar(select(DartFinancialDay)) is None


def test_shares_are_not_asked_for_where_no_annual_report_came(fake_dart):
    with session_factory()() as db:
        seed(db, 2)
        fake_dart["replies"] = [[account()], "013"]  # the second company is not in the first year's answer
        dart.collect(db, first=2015, last=2016)
        fake_dart["calls"].clear()
        fake_dart["replies"] = ["013"]
        assert dart.collect(db, first=2015, last=2016, shares=True)["calls"] == 1
        assert [call[1:3] for call in fake_dart["calls"]] == [("00000001", "2015")]
