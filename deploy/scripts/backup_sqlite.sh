#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${KICKODDS_APP_DIR:-$(cd "${SCRIPT_DIR}/../.." && pwd)}"
ENV_FILE="${KICKODDS_WORKER_ENV:-/etc/kickodds/worker.env}"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

DB_PATH="${KICKODDS_DB_PATH:-${APP_DIR}/data/kickodds.db}"
BACKUP_DIR="${KICKODDS_BACKUP_DIR:-${APP_DIR}/backups}"
RETENTION_DAYS="${KICKODDS_BACKUP_RETENTION_DAYS:-14}"

if [[ ! -f "${DB_PATH}" ]]; then
  echo "SQLite database not found at ${DB_PATH}; skipping backup"
  exit 0
fi

mkdir -p "${BACKUP_DIR}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TMP_BACKUP="${BACKUP_DIR}/.kickodds-${STAMP}.db.tmp"
FINAL_BACKUP="${BACKUP_DIR}/kickodds-${STAMP}.db.gz"

trap 'rm -f "${TMP_BACKUP}" "${TMP_BACKUP}.gz"' EXIT

sqlite3 "${DB_PATH}" ".timeout 10000" ".backup '${TMP_BACKUP}'"
gzip -9 "${TMP_BACKUP}"
mv "${TMP_BACKUP}.gz" "${FINAL_BACKUP}"
chmod 640 "${FINAL_BACKUP}"

find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'kickodds-*.db.gz' -mtime "+${RETENTION_DAYS}" -delete
echo "Backup saved: ${FINAL_BACKUP}"
