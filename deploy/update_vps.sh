#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/opt/kickodds"
ENV_DIR="/etc/kickodds"
WORKER_ENV="${ENV_DIR}/worker.env"
DB_PATH="${APP_DIR}/data/kickodds.db"
ENABLE_MIRROR="false"

usage() {
  cat <<'EOF'
Usage: sudo bash /opt/kickodds/deploy/update_vps.sh [options]

Options:
  --enable-supabase-mirror  Aktifkan mode mirror otomatis Supabase -> SQLite lokal VPS
  -h, --help                Tampilkan bantuan ini
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --enable-supabase-mirror)
      ENABLE_MIRROR="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumen tidak dikenal: $1" >&2
      usage
      exit 2
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "Jalankan dengan sudo: sudo bash /opt/kickodds/deploy/update_vps.sh" >&2
  exit 1
fi

upsert_env() {
  local file="$1" key="$2" val="$3"
  touch "${file}"
  if grep -q "^${key}=" "${file}"; then
    local tmp
    tmp="$(mktemp)"
    grep -v "^${key}=" "${file}" > "${tmp}" || true
    printf '%s=%s\n' "${key}" "${val}" >> "${tmp}"
    mv "${tmp}" "${file}"
  else
    printf '%s=%s\n' "${key}" "${val}" >> "${file}"
  fi
}

echo "==> [1/5] Menarik kode terbaru dari Git..."
sudo -H -u kickodds git -C "${APP_DIR}" pull --ff-only
chmod +x "${APP_DIR}/deploy/scripts/"*.sh "${APP_DIR}/deploy/"*.sh

mkdir -p "${ENV_DIR}"
touch "${WORKER_ENV}"
if ! grep -q '^KICKODDS_DB_PATH=' "${WORKER_ENV}"; then
  echo "KICKODDS_DB_PATH=${DB_PATH}" >> "${WORKER_ENV}"
fi
if ! grep -q '^KICKODDS_FORCE_IPV4=' "${WORKER_ENV}"; then
  echo 'KICKODDS_FORCE_IPV4=1' >> "${WORKER_ENV}"
fi

if [[ "${ENABLE_MIRROR}" == "true" ]]; then
  echo "==> Mengaktifkan mode mirror otomatis (Supabase -> SQLite lokal VPS)..."
  CUR_SB_URL="$(grep '^SUPABASE_URL=' "${WORKER_ENV}" | head -n1 | cut -d= -f2- || true)"
  CUR_SB_KEY="$(grep '^SUPABASE_SERVICE_ROLE_KEY=' "${WORKER_ENV}" | head -n1 | cut -d= -f2- || true)"
  MIRROR_URL="${MIRROR_SUPABASE_URL:-${CUR_SB_URL}}"
  MIRROR_KEY="${MIRROR_SUPABASE_SERVICE_ROLE_KEY:-${CUR_SB_KEY}}"
  if [[ -z "${MIRROR_URL}" ]]; then
    read -rp "Masukkan SUPABASE_URL: " MIRROR_URL
  fi
  if [[ -z "${MIRROR_KEY}" ]]; then
    read -rsp "Masukkan SUPABASE_SERVICE_ROLE_KEY: " MIRROR_KEY
    echo
  fi
  if [[ -z "${MIRROR_URL}" || -z "${MIRROR_KEY}" ]]; then
    echo "Mode mirror butuh SUPABASE_URL dan SUPABASE_SERVICE_ROLE_KEY." >&2
    exit 1
  fi
  upsert_env "${WORKER_ENV}" "KICKODDS_SYNC_MODE" "supabase_mirror"
  upsert_env "${WORKER_ENV}" "SUPABASE_URL" "${MIRROR_URL}"
  upsert_env "${WORKER_ENV}" "SUPABASE_SERVICE_ROLE_KEY" "${MIRROR_KEY}"
fi

chown root:kickodds "${WORKER_ENV}"
chmod 640 "${WORKER_ENV}"

echo "==> [2/5] Memperbarui dependensi Python worker..."
sudo -H -u kickodds "${APP_DIR}/worker/.venv/bin/pip" install --quiet -r "${APP_DIR}/worker/requirements.txt"

if grep -q '^KICKODDS_SYNC_MODE=supabase_mirror$' "${WORKER_ENV}"; then
  echo "==> Menyinkronkan snapshot terbaru Supabase ke SQLite lokal (${DB_PATH})..."
  sudo -H -u kickodds "${APP_DIR}/deploy/scripts/run_worker.sh" full
fi

echo "==> [3/5] Membangun ulang Next.js web..."
(
  cd "${APP_DIR}/web"
  sudo -H -u kickodds npm ci --no-audit --no-fund
  sudo -H -u kickodds env \
    NODE_OPTIONS="--max-old-space-size=1280" \
    KICKODDS_DB_PATH="${DB_PATH}" \
    npm run build
)

echo "==> [4/5] Memperbarui systemd units & restart kickodds-web..."
cp "${APP_DIR}/deploy/systemd/"kickodds-*.service /etc/systemd/system/
cp "${APP_DIR}/deploy/systemd/"kickodds-*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl restart kickodds-web.service
systemctl enable --now kickodds-update.timer kickodds-lineups.timer kickodds-backup.timer
if grep -q '^KICKODDS_SYNC_MODE=supabase_mirror$' "${WORKER_ENV}"; then
  systemctl disable --now kickodds-backtest.timer 2>/dev/null || true
fi

echo "==> [5/5] Memeriksa /api/health..."
for _ in $(seq 1 15); do
  if HEALTH_OUT="$(curl -fsS http://127.0.0.1:3000/api/health 2>/dev/null)"; then
    echo "    OK: ${HEALTH_OUT}"
    exit 0
  fi
  sleep 1
done

echo "PERINGATAN: /api/health belum merespons 200. Cek: journalctl -u kickodds-web -n 50 --no-pager" >&2
exit 1
