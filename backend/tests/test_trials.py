"""Trials of rule combinations: every entry set with every exit over two periods, the first reason a combination fails, and registering one that held up."""
from datetime import date

from app.backtest import trials
from app.db import session_factory
from app.models import ComboTrial
from tests.test_backtest import stored_bars  # noqa: F401  a fixture

PATH = "/api/combination-trials"
GOOD = {"trades": 12, "net_pnl_krw": 50_000, "return_pct": 5.0, "max_drawdown_pct": 1.2, "profit_factor": 1.8, "win_rate_pct": 58.3}
BODY = {"entries": [[{"factor": "cond.trend_up"}], [{"factor": "cond.trend_up"}, {"factor": "high.near120", "op": ">=", "value": 0.95}]], "exits": [{"hold_days": 0}, {"hold_days": 5}],
        "high_days": 20, "select_start": "2026-01-05", "select_end": "2026-06-30", "check_start": "2026-07-01", "check_end": "2026-10-30", "universe": {"kind": "symbols", "symbols": ["005930", "000660"]}}


def test_the_first_reason_that_holds_is_the_one_given():
    assert trials.reason_of(GOOD, GOOD) is None
    assert trials.reason_of({**GOOD, "net_pnl_krw": -1, "max_drawdown_pct": 9, "trades": 2}, {**GOOD, "net_pnl_krw": -1}) == "select_loss"
    assert trials.reason_of(GOOD, {**GOOD, "net_pnl_krw": -1, "max_drawdown_pct": 9}) == "check_loss"
    assert trials.reason_of({**GOOD, "trades": 3}, {**GOOD, "max_drawdown_pct": 3.01}) == "drawdown"
    assert trials.reason_of({**GOOD, "max_drawdown_pct": 3.0, "trades": 9}, GOOD) == "few_trades"
    # A period without a trade has no profit and no drawdown: it fails for its number of trades.
    assert trials.reason_of({"trades": 0}, {"trades": 0}) == "few_trades"


def test_a_trial_runs_every_combination_over_both_periods_and_only_one_that_held_up_becomes_a_strategy(signed_in, fake, monkeypatch):
    asked = []

    def canned(symbols, period, params, account):
        asked.append((params.rules, params.hold_days, period[0]))
        if params.hold_days == 5 and period[0] == "2026-07-01":
            return {**GOOD, "net_pnl_krw": -3_000, "return_pct": -0.3}  # the swing exit loses on the checking period
        if ";" in params.rules and params.hold_days == 0:
            return {**GOOD, "trades": 4}                                 # the narrower entry trades too rarely
        return GOOD

    monkeypatch.setattr(trials, "measured", canned)
    monkeypatch.setattr(trials, "start", trials.execute)
    made = signed_in.post(PATH, json=BODY)
    assert made.status_code == 202, made.text
    trial = signed_in.get(f"{PATH}/{made.json()['trial_id']}").json()
    assert (trial["status"], trial["progress_pct"], trial["combination_count"], trial["passed_count"], trial["universe"]["symbol_count"]) == ("succeeded", 100, 4, 1, 2)
    assert len(asked) == 8 and asked[0] == ("cond.trend_up", 0, "2026-01-05") and asked[1] == ("cond.trend_up", 0, "2026-07-01")
    assert [(c["rules"], c["hold_days"], c["reason"]) for c in trial["combinations"]] == [
        ("cond.trend_up", 0, None), ("cond.trend_up", 5, "check_loss"), ("cond.trend_up;high.near120>=0.95", 0, "few_trades"), ("cond.trend_up;high.near120>=0.95", 5, "check_loss")]
    assert "상승 추세" in trial["combinations"][0]["description"] and trial["combinations"][0]["select"]["return_pct"] == 5.0 and trial["limits"] == {"max_drawdown_pct": 3.0, "min_trades": 10}
    assert signed_in.get(PATH).json()["trials"][0]["trial_id"] == trial["trial_id"]
    # A combination with a reason can not be registered. The one without becomes a strategy, once.
    register = f"{PATH}/{trial['trial_id']}/strategies"
    refused = signed_in.post(register, json={"index": 1, "name": "스윙 조합"})
    assert (refused.status_code, refused.json()["code"], refused.json()["detail"]) == (409, "combination_not_passed", "check_loss")
    assert signed_in.post(register, json={"index": 9, "name": "없는 조합"}).json()["code"] == "combination_not_found"
    built = signed_in.post(register, json={"index": 0, "name": "시험을 통과한 조합"})
    assert built.status_code == 201, built.text
    listed = {s["key"]: s for s in signed_in.get("/api/strategies").json()["strategies"]}[built.json()["key"]]
    assert listed["built"] is True and listed["versions"][0]["status"] == "untested" and listed["versions"][0]["params"]["rules"] == "cond.trend_up" and listed["versions"][0]["params"]["hold_days"] == 0
    assert signed_in.post(register, json={"index": 0, "name": "다시"}).json()["code"] == "combination_registered"
    assert signed_in.get(f"{PATH}/{trial['trial_id']}").json()["combinations"][0]["strategy_id"] == built.json()["strategy_id"]
    assert signed_in.get(f"{PATH}/999999").json()["code"] == "trial_not_found"


def test_a_request_that_can_not_be_run_is_refused(signed_in, fake, monkeypatch):
    monkeypatch.setattr(trials, "start", lambda trial_id: None)
    code = lambda change: signed_in.post(PATH, json={**BODY, **change}).json()["code"]  # noqa: E731
    assert code({"check_start": "2026-06-30"}) == "periods_overlap"
    assert code({"select_start": "2026-07-01"}) == "invalid_period"
    assert code({"check_end": "2099-01-01"}) == "invalid_period"
    assert code({"entries": [[{"factor": "cond.trend_up", "op": ">=", "value": 1}]]}) == "invalid_rules"
    assert code({"entries": [[{"factor": "cond.trend_up"}], [{"factor": "cond.trend_up"}]]}) == "duplicate_rule"
    assert code({"entries": [[{"factor": f}] for f in ("cond.trend_up", "cond.new_high20", "cond.fell_hard", "cond.rsi_low")], "exits": [{"hold_days": n} for n in range(4)]}) == "too_many_combinations"
    assert code({"universe": {"kind": "symbols", "symbols": []}}) == "universe_empty"
    assert code({"account": {"budget_krw": 0}}) == "invalid_account"
    # One trial at a time.
    assert signed_in.post(PATH, json=BODY).status_code == 202
    again = signed_in.post(PATH, json=BODY)
    assert (again.status_code, again.json()["code"], again.json()["retryable"]) == (409, "trial_running", True)


def test_a_trial_goes_through_the_backtest_engine(signed_in, fake, stored_bars, monkeypatch):  # noqa: F811
    monkeypatch.setattr(trials, "start", trials.execute)
    body = {**BODY, "entries": [[{"factor": "cond.trend_up"}]], "exits": [{"hold_days": 0}], "select_start": "2026-11-02", "select_end": "2026-11-02", "check_start": "2026-11-03", "check_end": "2026-11-03",
            "universe": {"kind": "symbols", "symbols": ["AAA111", "BBB222"]}}
    made = signed_in.post(PATH, json=body)
    assert made.status_code == 202, made.text
    trial = signed_in.get(f"{PATH}/{made.json()['trial_id']}").json()
    assert trial["status"] == "succeeded", trial["error"]
    only = trial["combinations"][0]
    # One day is far too short to pass: whatever it traded, the combination is held back for a reason.
    assert isinstance(only["select"]["trades"], int) and only["check"]["trades"] == 0 and only["reason"] in trials.REASONS
    with session_factory()() as db:
        assert db.get(ComboTrial, int(trial["trial_id"])).request["universe"]["symbols"] == ["AAA111", "BBB222"]
    assert date.fromisoformat(trial["check_end"]) == date(2026, 11, 3)
