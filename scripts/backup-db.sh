#!/usr/bin/env bash
# Dumps the StockPilot database to /root/backups and keeps the last 14 days. Run by stockpilot-backup.timer.
# Restore: docker exec -i stockpilot_postgres pg_restore -U <user> -d stockpilot --clean < /root/backups/stockpilot-YYYYMMDD.pgdump
set -euo pipefail
dir="${STOCKPILOT_BACKUP_DIR:-/root/backups}"
file="$dir/stockpilot-$(date +%Y%m%d).pgdump"
install -d -m 700 "$dir"
# The database superuser of the container dumps it, so no password leaves the container.
docker exec stockpilot_postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc stockpilot' > "$file.part"
# A dump that pg_restore can not list is not kept as a backup.
docker exec -i stockpilot_postgres pg_restore -l < "$file.part" > /dev/null
mv "$file.part" "$file"
chmod 600 "$file"
find "$dir" -name 'stockpilot-*.pgdump' -mtime +14 -delete
echo "backup $(du -h "$file" | cut -f1) $file"
