#!/usr/bin/env bash
# Nightly: add to cron.  0 2 * * * /opt/amate/deploy/backup.sh
set -euo pipefail
OUT=/var/backups/amate; mkdir -p "$OUT"
pg_dump "$AMATE_DATABASE_URL" | gzip > "$OUT/amate_$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
find "$OUT" -name 'amate_*.sql.gz' -mtime +14 -delete
# TODO Phase 1 exit: copy $OUT to off-box storage and test a restore.
