#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
dir=${STOCKPILOT_BACKUP_DIR:-/root/backups}
container=${STOCKPILOT_POSTGRES_CONTAINER:-stockpilot_postgres}

if (( $# > 1 )); then
    echo "덤프 파일 한 개만 지정하세요." >&2
    exit 2
fi
if (( $# == 0 )); then
    shopt -s nullglob
    dumps=("$dir"/stockpilot-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9].pgdump)
    if (( ${#dumps[@]} == 0 )); then
        echo "시험할 일별 백업이 없습니다." >&2
        exit 1
    fi
    dump=${dumps[-1]}
else
    dump=$1
fi
if [[ $dump != *.pgdump || ! -f $dump || ! -s $dump || ! -r $dump ]]; then
    echo "읽을 수 있는 PostgreSQL 덤프 파일을 지정하세요." >&2
    exit 2
fi

read -r uuid < /proc/sys/kernel/random/uuid
temporary="stockpilot_verify_${uuid//-/}"
db_command() {
    docker exec -i "$container" sh -eu -c 'cmd=$1; shift; exec "$cmd" -U "${POSTGRES_USER:-postgres}" "$@"' sh "$@"
}
cleanup() {
    result=$?
    if ! db_command dropdb --if-exists "$temporary" </dev/null; then
        echo "임시 시험 DB 삭제에 실패했습니다: $temporary" >&2
        result=1
    fi
    exit "$result"
}

db_command createdb --template=template0 "$temporary" </dev/null
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
if ! db_command pg_restore --dbname="$temporary" --exit-on-error --single-transaction --no-owner --no-privileges < "$dump" 2>/dev/null; then
    echo "임시 DB 복원에 실패했습니다." >&2
    exit 1
fi
db_command psql -XAt -v ON_ERROR_STOP=1 --dbname="$temporary" <<'SQL'
BEGIN READ ONLY;
SELECT 'tables=' || count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';
SELECT 'alembic_version=' || version_num FROM public.alembic_version;
SELECT 'orders=' || count(*) FROM public.orders;
SELECT 'fills=' || count(*) FROM public.fills;
SELECT 'trade_plans=' || count(*) FROM public.trade_plans;
DO $$ BEGIN
    IF (SELECT count(*) FROM public.alembic_version) <> 1 THEN
        RAISE EXCEPTION 'Unexpected migration version count';
    END IF;
END $$;
COMMIT;
SQL
