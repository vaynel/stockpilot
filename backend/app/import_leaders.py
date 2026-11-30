"""Copies the supply leaders MyFin recorded each morning: the stocks institutions and foreigners both bought.

The backtest uses them to narrow each day to those stocks. Running it again adds only new days.

    ./run.sh python -m app.import_leaders
"""
import os
from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql import insert

from .db import session_factory
from .models import SupplyLeader

QUERY = """select distinct s.trade_date, i.ticker from scalp_radar_snapshots s join scalp_radar_snapshot_items i on i.snapshot_id = s.id
           where i.leader_universe and i.ticker ~ '^[0-9A-Z]{6}$'"""


def main() -> None:
    with create_engine(os.environ["MYFIN_DATABASE_URL"]).connect() as source:
        rows = [{"trade_date": datetime.strptime(day, "%Y%m%d").date(), "symbol": symbol, "source": "myfin:scalp_radar"} for day, symbol in source.execute(text(QUERY))]
    with session_factory()() as db:
        for start in range(0, len(rows), 1000):
            db.execute(insert(SupplyLeader).values(rows[start:start + 1000]).on_conflict_do_nothing())
        db.commit()
    print("supply leaders", len(rows), "days", len({r["trade_date"] for r in rows}))


if __name__ == "__main__":
    main()
