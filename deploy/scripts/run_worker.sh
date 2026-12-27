#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-full}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${KICKODDS_APP_DIR:-$(cd "${SCRIPT_DIR}/../.." && pwd)}"
WORKER_DIR="${APP_DIR}/worker"
PYTHON_BIN="${WORKER_DIR}/.venv/bin/python"
ENV_FILE="${KICKODDS_WORKER_ENV:-/etc/kickodds/worker.env}"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

export KICKODDS_DB_PATH="${KICKODDS_DB_PATH:-${APP_DIR}/data/kickodds.db}"
DATA_DIR="$(dirname "${KICKODDS_DB_PATH}")"
mkdir -p "${DATA_DIR}"

if [[ ! -x "${PYTHON_BIN}" ]]; then
  echo "Python venv not found at ${PYTHON_BIN}" >&2
  exit 1
fi

LOCK_FILE="${DATA_DIR}/worker.lock"
exec 9>"${LOCK_FILE}"
if ! flock -w 900 9; then
  echo "Timed out waiting for worker lock ${LOCK_FILE}" >&2
  exit 1
fi

cd "${WORKER_DIR}"

if [[ "${KICKODDS_SYNC_MODE:-direct}" == "supabase_mirror" ]]; then
  exec "${PYTHON_BIN}" state.py --replace
fi

case "${MODE}" in
  full)
    exec "${PYTHON_BIN}" run_all.py --skip-backtest
    ;;
  lineups)
    exec "${PYTHON_BIN}" run_all.py --lineups-only
    ;;
  backtest)
    exec "${PYTHON_BIN}" -m model.backtest
    ;;
  seed)
    exec "${PYTHON_BIN}" run_all.py
    ;;
  *)
    echo "Usage: $0 {full|lineups|backtest|seed}" >&2
    exit 2
    ;;
esac
