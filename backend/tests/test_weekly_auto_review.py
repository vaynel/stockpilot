"""The weekly automation review compares the historical theme sample, fills and closing prices on common dates."""
from datetime import date, datetime, time, timedelta

from app.brokers.base import KST
from app.db import session_factory
from app.models import DailyBar, Fill, MarketDay, RealizedMatch, Stock, Strategy, StrategyVersion, ThemeDay, TradePlan
from app.reports import weekly
from .test_reports import connect


def test_historical_theme_review_counts_overlaps_once_and_keeps_buys_separate_from_exits(signed_in):
    account = connect(signed_in)
    monday = date(2026, 1, 5)
    base, end = monday - timedelta(days=3), monday + timedelta(days=3)
    friday = end + timedelta(days=1)
    at = datetime.combine(monday, time(11), KST)
    with session_factory()() as db:
        db.add_all([MarketDay(day=day, is_open=True) for day in (base, end, friday)])
        for number, price in enumerate((110, 120, 130, 140, 150, 100, 90, None), 1):
            symbol = f"TEST{number}"
            db.add(Stock(symbol=symbol, name=f"예시{number}"))
            for day, close in ((base, 100), (end, price)):
                if close is not None:
                    db.add(DailyBar(symbol=symbol, trade_date=day, open_krw=close, high_krw=close, low_krw=close,
                                    close_krw=close, volume=100, turnover_krw=100 * close))
        db.add(ThemeDay(trade_date=monday, slot="close", theme_code="T2", name="주간 상승", stock_count=3, rising_count=3,
                        falling_count=0, change_pct=3, main_stocks="예시1, 예시3, 예시8", source="example"))
        for symbol, source in (("TEST1", "auto"), ("TEST2", "personal")):
            db.add(Fill(account_id=account, symbol=symbol, fill_key=symbol, executed_at=at, side="buy", qty=1, price_krw=99,
                        amount_krw=99, source=source, granularity="single"))
        # The matched exit confirms the same automatic entry; counting dates prevents duplicate buys.
        for symbol, entry, exit_at, method in (("TEST1", at, at, "auto"), ("TEST4", at - timedelta(days=8), at, "auto"),
                                                ("TEST3", at, at + timedelta(days=9), "auto"), ("TEST2", at, at, "personal")):
            db.add(RealizedMatch(account_id=account, symbol=symbol, entry_source=method, exit_source=method, method=method, entry_at=entry,
                                 exit_at=exit_at, entry_price_krw=100, exit_price_krw=101, qty=1, gross_pnl_krw=1, net_pnl_krw=1))
        strategy = Strategy(key="theme_review_test", name="테스트")
        db.add(strategy)
        db.flush()
        version = StrategyVersion(strategy_id=strategy.strategy_id, version_no=1, params={}, status="passed")
        db.add(version)
        db.flush()
        for symbol, strategy_id in (("TEST2", version.version_id), ("TEST3", None)):
            db.add(TradePlan(account_id=account, symbol=symbol, trade_date=monday, version_id=strategy_id, budget_krw=100, stop_pct=1, trail_pct=1))
        db.flush()
        leaders = {monday: [{"theme_code": "T1", "name": "오전 주도", "main_stocks": "예시1, 예시2, 예시4, 식별불가"}]}
        result = weekly.auto_review(db, [account], monday, friday, leaders, weekly._closing_themes(db, monday, friday), weekly.trades_of(db, [account], monday, friday))
    assert result["auto"] == {"buy_symbols": 1, "bought_stocks": [{"symbol": "TEST1", "name": "예시1", "buy_days": [monday]}], "plan_symbols": 1, "exit_count": 2, "realized_pnl_krw": 2}
    assert result["sample"] == {"named_count": 6, "matched_count": 5, "measured_count": 4, "rising_count": 4, "bought_rising_count": 1,
                                "planned_only_rising_count": 1, "unbought_rising_count": 3, "closed_count": 2, "realized_pnl_krw": 2}
    morning, close = result["themes"]
    assert morning["morning_days"] == [monday] and morning["close_rank"] is None and morning["unmatched_names"] == ["식별불가"]
    assert close["close_rank"] == 1 and close["morning_days"] == [] and close["stocks"][-1]["change_pct"] is None
    market = result["market_leaders"]
    assert (market["start_date"], market["end_date"], market["measured_count"]) == (base, end, 7)
    assert [s["change_pct"] for s in market["stocks"]] == [50, 40, 30, 20, 10]
    by_symbol = {s["symbol"]: s for s in market["stocks"]}
    assert by_symbol["TEST1"]["buy_days"] == [monday] and by_symbol["TEST1"]["themes"] == ["오전 주도", "주간 상승"]
    assert by_symbol["TEST4"]["buy_days"] == [] and by_symbol["TEST4"]["exit_count"] == 1
    assert by_symbol["TEST3"]["buy_days"] == [] and by_symbol["TEST3"]["plan_days"] == [] and by_symbol["TEST3"]["realized_pnl_krw"] is None
