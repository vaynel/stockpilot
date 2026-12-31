"""서비스 실패와 거래일 자료 점검 결과를 기록한다."""
import argparse
import os
from datetime import timedelta
from pathlib import Path

import httpx
from sqlalchemy import func, select, text

from . import notify, wording
from .auth import now
from .brokers.base import KST
from .config import settings
from .db import session_factory
from .models import DailyBar, MarketDay, Notification, ThemeDay, User

SERVICES = ("collect", "widefill", "market-daily", "backup", "reports", "api", "trader", "daytrader", "daily-check", "verify-backup", "docmost-sync", "alpha-hunt", "paper", "closing", "forward")


def record(db, issue: str, message: str) -> None:
    db.execute(text("select pg_advisory_xact_lock(31472, hashtext(:issue))"), {"issue": issue})
    cutoff = now() - timedelta(hours=1)
    recent = select(Notification.user_id).where(
        Notification.kind == "job_failed", Notification.text == message, Notification.created_at > cutoff,
    )
    for user in db.scalars(select(User.user_id).where(User.role == "owner", User.user_id.not_in(recent))):
        notify.emit(db, user, "job_failed", message)
    db.commit()


def open_day(db, day):
    known = db.get(MarketDay, day)
    return known.is_open if known else day.weekday() < 5


def fresh_backup(directory, moment):
    for path in directory.glob("stockpilot-" + "[0-9]" * 8 + ".pgdump"):
        stat = path.stat()
        if stat.st_size and 0 <= moment.timestamp() - stat.st_mtime <= 86400:
            return True
    return False


def daily(db, moment, directory):
    today = moment.astimezone(KST).date()
    if not open_day(db, today):
        return
    previous = today - timedelta(days=1)
    while not open_day(db, previous):
        previous -= timedelta(days=1)
    counts = dict(db.execute(select(DailyBar.trade_date, func.count()).where(
        DailyBar.trade_date.in_([previous, today])).group_by(DailyBar.trade_date)).all())
    if not counts.get(previous) or counts.get(today, 0) * 100 < counts[previous] * 98:
        record(db, "bars", "오늘 일봉이 일부 빠졌습니다\n영향: 전 거래일보다 종목 수가 적습니다. 차트와 전략 계산이 틀릴 수 있습니다.\n서버에서 볼 것: journalctl -u stockpilot-market-daily")
    if not db.scalar(select(ThemeDay.theme_code).where(ThemeDay.trade_date == today, ThemeDay.slot == "0930").limit(1)):
        record(db, "themes", "오늘 아침 테마 자료가 없습니다\n영향: 주도 테마 화면이 비어 보일 수 있습니다.\n서버에서 볼 것: journalctl -u stockpilot-collect")
    if not fresh_backup(directory, moment):
        record(db, "backup-age", "하루 동안 DB 백업이 없습니다\n영향: 지금 서버에 문제가 나면 오늘 기록을 되살리지 못합니다.\n서버에서 볼 것: journalctl -u stockpilot-backup")
    try:
        response = httpx.get(settings().elasticsearch_url.rstrip("/") + "/_cluster/health",
                             params={"filter_path": "status"}, timeout=3)
        response.raise_for_status()
        healthy = response.json().get("status") == "green"
    except (httpx.HTTPError, ValueError):
        healthy = False
    if not healthy:
        record(db, "elasticsearch", "분봉 저장소에 문제가 있습니다\n영향: 전략이 분봉을 읽지 못하면 매수 신호를 놓칠 수 있습니다.\n서버에서 볼 것: Elasticsearch 클러스터 상태")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("job", choices=["daily", *[f"stockpilot-{name}.service" for name in SERVICES]])
    job = parser.parse_args().job
    with session_factory()() as db:
        if job == "daily":
            daily(db, now(), Path(os.environ.get("STOCKPILOT_BACKUP_DIR", "/root/backups")))
        else:
            record(db, job, wording.job(job))
        notify.deliver(db, kind="job_failed")


if __name__ == "__main__":
    main()
