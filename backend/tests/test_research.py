"""Research candidates: what is written about a rule, the validation table of backtests over the same period, and the decision."""
from datetime import date

from sqlalchemy import select

from app.backtest import service
from app.db import session_factory
from app.models import BacktestRun, Strategy, User

PATH = "/api/research-candidates"
BODY = {"name": "터틀 20일 돌파", "source": "github.com/example/turtle", "revision": "a1b2c3d", "original_rule": "20일 고가를 넘으면 사고 10일 저가를 깨면 판다",
        "local_changes": "가격 제한폭과 동시호가를 반영해 진입을 09:05 뒤로 미뤘다", "hypothesis": "국내 대형주에서도 돌파 뒤 5일 수익률이 양수다"}


def run(db, key, start, end, status="succeeded", **metrics) -> str:
    version = db.scalar(select(Strategy).where(Strategy.key == key)).versions[0]
    made = BacktestRun(user_id=db.scalar(select(User.user_id)), version_id=version.version_id, purpose="research", status=status, start_date=start, end_date=end,
                       universe={"kind": "symbols", "symbols": ["005930"]}, account={}, criteria={}, metrics=metrics or None, verdict="passed" if metrics else None)
    db.add(made)
    db.commit()
    return str(made.run_id)


def test_a_candidate_gets_its_table_and_is_adopted_only_with_a_row(signed_in, fake):
    made = signed_in.post(PATH, json={**BODY, "status": "adopted"})
    assert made.status_code == 201, made.text
    candidate = made.json()
    # It starts open whatever was sent, and it is told apart by its source, revision and changes.
    assert (candidate["status"], candidate["decided_at"], candidate["source"], candidate["revision"], candidate["validations"]) == ("open", None, "github.com/example/turtle", "a1b2c3d", [])
    assert signed_in.post(PATH, json=BODY).json()["code"] == "candidate_name_taken"
    assert signed_in.post(PATH, json={**BODY, "name": "다른 후보", "source": ""}).status_code == 422
    path = f"{PATH}/{candidate['candidate_id']}"
    assert signed_in.put(path, json={**BODY, "status": "adopted"}).json()["code"] == "candidate_not_validated"
    with session_factory()() as db:
        service.ensure_strategies(db)
        mine = run(db, "example_range", date(2026, 1, 5), date(2026, 6, 30), trades=41, return_pct=6.2, max_drawdown_pct=2.4, profit_factor=1.5)
        base = run(db, "example_high", date(2026, 1, 5), date(2026, 6, 30), trades=60, return_pct=1.1, max_drawdown_pct=4.0, profit_factor=1.1)
        other = run(db, "example_high", date(2026, 2, 1), date(2026, 6, 30), trades=50, return_pct=2.0, max_drawdown_pct=3.0)
        going = run(db, "example_range", date(2026, 1, 5), date(2026, 6, 30), status="running")
    rows = f"{path}/validations"
    # The comparison has to cover the same period, a run has to be finished, and a run is not compared with itself.
    assert signed_in.post(rows, json={"run_id": mine, "compare_run_id": other}).json()["code"] == "periods_differ"
    assert signed_in.post(rows, json={"run_id": mine, "compare_run_id": mine}).json()["code"] == "periods_differ"
    assert signed_in.post(rows, json={"run_id": going}).json()["code"] == "backtest_not_finished"
    assert signed_in.post(rows, json={"run_id": "999999"}).json()["code"] == "backtest_not_found"
    added = signed_in.post(rows, json={"run_id": mine, "compare_run_id": base, "counter_example": "3월의 급락 주간에는 돌파가 모두 손절로 끝났다"})
    assert added.status_code == 201, added.text
    row = added.json()["validations"][0]
    assert (row["run"]["strategy_name"], row["run"]["return_pct"], row["run"]["max_drawdown_pct"], row["compare"]["return_pct"], row["compare"]["start_date"]) == ("예시 시초 돌파", 6.2, 2.4, 1.1, "2026-01-05")
    assert row["counter_example"].startswith("3월의 급락")
    # With a row the investor can decide, and the decision has its time. Going back to open clears it.
    decided = signed_in.put(path, json={**BODY, "status": "adopted"}).json()
    assert decided["status"] == "adopted" and decided["decided_at"]
    assert signed_in.put(path, json={**BODY, "status": "open"}).json()["decided_at"] is None
    assert signed_in.put(path, json={**BODY, "status": "rejected", "hypothesis": ""}).json()["hypothesis"] is None
    assert "candidate.decide" in [e["action"] for e in signed_in.get("/api/audit").json()["events"]]
    assert signed_in.get(PATH).json()["candidates"][0]["name"] == "터틀 20일 돌파" and signed_in.get(path).json()["status"] == "rejected"
    # Adopting made no strategy and no assignment.
    assert signed_in.get("/api/assignments").json()["assignments"] == []
    # A row and the candidate can be removed. The backtest runs stay.
    assert signed_in.delete(f"{rows}/{row['validation_id']}").status_code == 204 and signed_in.delete(f"{rows}/{row['validation_id']}").json()["code"] == "validation_not_found"
    assert signed_in.delete(path).status_code == 204 and signed_in.get(path).json()["code"] == "candidate_not_found"
    assert signed_in.get(f"/api/backtests/{mine}").status_code == 200
