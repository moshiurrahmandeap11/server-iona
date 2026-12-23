#!/usr/bin/env bash
# Daily PostgreSQL backup script for Iona (port 5433, database: ionadb).
# Credentials MUST come from environment or ~/.pgpass — never hardcode passwords!
#
# Example cron (daily at 02:30 UTC / 08:30 Asia/Dhaka):
#   30 2 * * * /opt/server-iona/deploy/backup_ionadb.sh >> /var/log/ionadb-backup.log 2>&1

set -euo pipefail

DB_HOST="${PGHOST:-127.0.0.1}"
DB_PORT="${PGPORT:-5433}"
DB_NAME="${PGDATABASE:-ionadb}"
DB_USER="${PGUSER:-ionadb_user}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/ionadb}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/${DB_NAME}_${TIMESTAMP}.dump"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Starting backup of ${DB_NAME} (${DB_HOST}:${DB_PORT}) -> ${OUT_FILE}"
pg_dump \
  --host="${DB_HOST}" \
  --port="${DB_PORT}" \
  --username="${DB_USER}" \
  --dbname="${DB_NAME}" \
  --format=custom \
  --no-owner \
  --no-acl \
  --file="${OUT_FILE}"

chmod 600 "${OUT_FILE}"
echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Backup complete: $(du -h "${OUT_FILE}" | cut -f1)"

# Retention cleanup
find "${BACKUP_DIR}" -type f -name "${DB_NAME}_*.dump" -mtime "+${RETENTION_DAYS}" -print -delete
echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Retention cleanup done (kept last ${RETENTION_DAYS} days)."
