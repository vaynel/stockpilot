"""Copies from MyFin what it knew about its rules and its themes of the day.

    ./run.sh python -m app.import_myfin_rules

Rules: every rule MyFin validated, with the verdict, the numbers behind it, the definition MyFin stored and the real
trades it attributed to the rule. They are reference records: StockPilot trades nothing from them.
Themes: the daily theme readings of MyFin, as raw as StockPilot's own.
Running it again replaces the copied rows.
"""
import ast
import os

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .db import session_factory
from .models import MyfinRule, ThemeDay

RULES = """select m.scenario_id, coalesce(s.name, m.scenario_id) as name, s.timeframe, s.lifecycle, m.validation_status, coalesce(s.description, '') as description, s.market_fit,
                  s.required, s.bonus, s.penalty, s.factor_conditions, s.exclusions, s.invalidation, s.builder_spec, m.sample_size, m.profit_factor, m.mdd_pct, m.benchmark,
                  m.metrics, m.window_start, m.window_end, m.dsr
           from auto_trading_scenario_validation_marks m left join scenarios s on s.scenario_id = m.scenario_id"""
SLOTS = "select scenario_id, rule_type, slot_role, param_formula from scenario_rule_slots order by scenario_id, sort_order"
# Keep the purchase amount separate from MyFin's validation metrics in older copies.
REAL_BOUGHT_KEY = "stockpilot_real_bought_krw"
REAL = """select scenario_id, count(*), sum(net_pnl), avg(return_pct),
                 case when count(*) filter (where entry_price > 0 and quantity > 0) = count(*)
                      then sum(entry_price * quantity) end
          from auto_trading_realized_trade_metrics group by scenario_id"""
THEMES = """select snapshot_date, source, theme_code, theme_name, stock_count, rising_count, falling_count, flu_rt, period_return, snapshot_meta->>'raw_main_stk', (snapshot_meta->>'turnover')::numeric
            from theme_snapshots where source in ('KIWOOM', 'KIWOOM_0930') and theme_code is not null"""


def import_rules(source: Connection, db: Session) -> list[dict]:
    """Replace the shared reference rules. The caller commits with the theme readings."""
    slots: dict[str, list] = {}
    for key, kind, role, formula in source.execute(text(SLOTS)):
        slots.setdefault(key, []).append({"rule_type": kind, "role": role, "formula": formula})
    real = {key: (count, pnl, average, bought) for key, count, pnl, average, bought in source.execute(text(REAL))}
    rules = []
    for r in source.execute(text(RULES)).mappings():
        metrics = dict(r["metrics"] or {})
        # MyFin stored the benchmark as the text of a Python dict.
        try:
            benchmark = ast.literal_eval(r["benchmark"]) if r["benchmark"] else {}
        except (ValueError, SyntaxError):
            benchmark = {}
        spec = r["builder_spec"] or {}
        count, pnl, average, bought = real.get(r["scenario_id"], (0, None, None, None))
        rules.append({"rule_key": r["scenario_id"], "name": r["name"], "timeframe": r["timeframe"], "lifecycle": r["lifecycle"], "validation_status": r["validation_status"],
                      "description": r["description"],
                      "definition": {"market_fit": r["market_fit"], "required": r["required"], "bonus": r["bonus"], "penalty": r["penalty"], "factor_conditions": r["factor_conditions"],
                                     "exclusions": r["exclusions"], "invalidation": r["invalidation"], "exit": spec.get("exit"), "entry": spec.get("entry_exec"), "slots": slots.get(r["scenario_id"], [])},
                      "sample_size": r["sample_size"] or 0, "profit_factor": r["profit_factor"], "mdd_pct": r["mdd_pct"], "avg_return_pct": metrics.get("raw_avg_return_pct"),
                      "stress_return_pct": metrics.get("stress_avg_return_pct"), "window_start": r["window_start"], "window_end": r["window_end"],
                      "metrics": {**metrics, REAL_BOUGHT_KEY: str(bought) if bought is not None else None,
                                  "benchmark": benchmark, "dsr_value": float(r["dsr"]) if r["dsr"] is not None else None},
                      "real_trades": count, "real_net_pnl_krw": pnl, "real_avg_return_pct": average})
    if not rules:
        raise ValueError("No MyFin rules to import")
    db.query(MyfinRule).delete()
    db.execute(insert(MyfinRule).values(rules))
    return rules


def main() -> None:
    with create_engine(os.environ["MYFIN_DATABASE_URL"]).connect() as source, session_factory()() as db:
        rules = import_rules(source, db)
        themes = [{"trade_date": day, "slot": "close" if kind == "KIWOOM" else "0930", "theme_code": code, "name": name, "stock_count": stocks or 0, "rising_count": rising or 0,
                   "falling_count": falling or 0, "change_pct": change or 0, "period_return_pct": period, "main_stocks": main or "", "turnover_krw": turnover, "source": "myfin"}
                  for day, kind, code, name, stocks, rising, falling, change, period, main, turnover in source.execute(text(THEMES))]
        for start in range(0, len(themes), 2000):
            statement = insert(ThemeDay).values(themes[start:start + 2000])
            # Rows copied before keep their place and take the turnover. Rows StockPilot read itself are left alone.
            db.execute(statement.on_conflict_do_update(index_elements=["trade_date", "slot", "theme_code"], set_={"turnover_krw": statement.excluded.turnover_krw}, where=ThemeDay.source == "myfin"))
        db.commit()
    print("rules", len(rules), "passed", sum(r["validation_status"] == "PASSED" for r in rules), "themes", len(themes), "days", len({t["trade_date"] for t in themes}))


if __name__ == "__main__":
    main()
