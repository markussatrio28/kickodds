#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/opt/kickodds"
ENV_DIR="/etc/kickodds"
DB_PATH="${APP_DIR}/data/kickodds.db"
DOMAIN=""
GEMINI_KEY=""
MIGRATE_SUPABASE="false"

usage() {
  cat <<'EOF'
Usage: sudo bash deploy/install_vps.sh [options]

Options:
  --domain <host>       Domain atau subdomain (mis. kickodds.domainanda.com)
  --gemini-key <key>    API key Gemini (opsional; kosongkan untuk mode NLP lokal)
  --migrate-supabase    Tarik histori Supabase sekali ke SQLite VPS (butuh URL & service key)
  -h, --help            Tampilkan bantuan ini
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)
      DOMAIN="${2:-}"
      shift 2
      ;;
    --gemini-key)
      GEMINI_KEY="${2:-}"
      shift 2
      ;;
    --migrate-supabase)
      MIGRATE_SUPABASE="true"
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
  echo "Jalankan script ini dengan sudo: sudo bash deploy/install_vps.sh --domain <domain>" >&2
  exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
  echo "Installer ini dibuat khusus untuk Ubuntu/Debian (apt-get tidak ditemukan)." >&2
  exit 1
fi

if [[ -z "${DOMAIN}" ]]; then
  read -rp "Masukkan domain/subdomain (mis. kickodds.domainanda.com): " DOMAIN
fi
DOMAIN="$(echo "${DOMAIN}" | sed -E 's#^[a-zA-Z]+://##; s#/.*$##; s#[[:space:]]+##g')"
if [[ -z "${DOMAIN}" || ! "${DOMAIN}" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; then
  echo "Format domain tidak valid: '${DOMAIN}'" >&2
  exit 1
fi

if [[ -z "${GEMINI_KEY}" && -t 0 && ! -f "${ENV_DIR}/worker.env" ]]; then
  read -rsp "Masukkan GEMINI_API_KEY (opsional, tekan Enter untuk lewati): " GEMINI_KEY
  echo
fi

MIGRATE_SUPABASE_URL="${MIGRATE_SUPABASE_URL:-}"
MIGRATE_SUPABASE_SERVICE_ROLE_KEY="${MIGRATE_SUPABASE_SERVICE_ROLE_KEY:-}"
if [[ "${MIGRATE_SUPABASE}" == "true" ]]; then
  if [[ -z "${MIGRATE_SUPABASE_URL}" ]]; then
    read -rp "Masukkan SUPABASE_URL (sekali pakai untuk migrasi): " MIGRATE_SUPABASE_URL
  fi
  if [[ -z "${MIGRATE_SUPABASE_SERVICE_ROLE_KEY}" ]]; then
    read -rsp "Masukkan SUPABASE_SERVICE_ROLE_KEY (sekali pakai untuk migrasi): " MIGRATE_SUPABASE_SERVICE_ROLE_KEY
    echo
  fi
  if [[ -z "${MIGRATE_SUPABASE_URL}" || -z "${MIGRATE_SUPABASE_SERVICE_ROLE_KEY}" ]]; then
    echo "Migrasi Supabase butuh SUPABASE_URL dan SUPABASE_SERVICE_ROLE_KEY." >&2
    exit 1
  fi
fi

echo "==> [1/9] Memeriksa swap (proteksi RAM 2 GB)..."
SWAP_KB="$(awk '/^SwapTotal:/ {print $2}' /proc/meminfo 2>/dev/null || echo 0)"
if [[ "${SWAP_KB}" -lt 1000000 ]]; then
  if [[ ! -f /swapfile ]]; then
    echo "    Membuat swapfile 2 GB di /swapfile..."
    fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
    chmod 600 /swapfile
    mkswap /swapfile >/dev/null
  fi
  swapon /swapfile || true
  if ! grep -q '^/swapfile ' /etc/fstab; then
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
  fi
fi

echo "==> [2/9] Menginstal dependensi sistem..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq \
  curl ca-certificates gnupg git sqlite3 \
  python3 python3-venv python3-pip \
  debian-keyring debian-archive-keyring apt-transport-https

NEED_NODE="true"
if command -v node >/dev/null 2>&1; then
  NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
  if [[ "${NODE_MAJOR}" -ge 24 ]]; then
    NEED_NODE="false"
  fi
fi
if [[ "${NEED_NODE}" == "true" ]]; then
  echo "    Menginstal Node.js 24.x (NodeSource)..."
  curl -fsSL https://deb.nodesource.com/setup_24.x | bash -
  apt-get install -y -qq nodejs
fi

if ! command -v caddy >/dev/null 2>&1; then
  echo "    Menginstal Caddy (HTTPS otomatis)..."
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  apt-get update -qq
  apt-get install -y -qq caddy
fi

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  echo "    Membuka port 80/tcp dan 443/tcp di UFW yang aktif..."
  ufw allow 80/tcp >/dev/null
  ufw allow 443/tcp >/dev/null
fi

echo "==> [3/9] Menyiapkan direktori ${APP_DIR} dan user kickodds..."
SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "${SOURCE_DIR}" != "${APP_DIR}" ]]; then
  mkdir -p "${APP_DIR}"
  cp -a "${SOURCE_DIR}/." "${APP_DIR}/"
fi

if ! id -u kickodds >/dev/null 2>&1; then
  useradd --system --home-dir "${APP_DIR}" --shell /usr/sbin/nologin kickodds
fi

mkdir -p "${APP_DIR}/data" "${APP_DIR}/backups" "${ENV_DIR}"
# Pastikan tidak ada file .env sisa yang mengalihkan app ke Supabase
rm -f "${APP_DIR}/.env" "${APP_DIR}/web/.env.local"
chmod +x "${APP_DIR}/deploy/scripts/"*.sh "${APP_DIR}/deploy/"*.sh
chown -R kickodds:kickodds "${APP_DIR}"

echo "==> [4/9] Menulis konfigurasi /etc/kickodds (mode SQLite mandiri)..."
cat > "${ENV_DIR}/web.env" <<EOF
NODE_ENV=production
HOSTNAME=127.0.0.1
PORT=3000
KICKODDS_DB_PATH=${DB_PATH}
EOF

if [[ ! -f "${ENV_DIR}/worker.env" || -n "${GEMINI_KEY}" ]]; then
  cat > "${ENV_DIR}/worker.env" <<EOF
KICKODDS_DB_PATH=${DB_PATH}
KICKODDS_FORCE_IPV4=1
GEMINI_MODEL=gemini-3.1-flash-lite
GEMINI_API_KEY=${GEMINI_KEY}
EOF
fi
if ! grep -q '^KICKODDS_FORCE_IPV4=' "${ENV_DIR}/worker.env"; then
  echo 'KICKODDS_FORCE_IPV4=1' >> "${ENV_DIR}/worker.env"
fi

chown root:kickodds "${ENV_DIR}/web.env" "${ENV_DIR}/worker.env"
chmod 640 "${ENV_DIR}/web.env" "${ENV_DIR}/worker.env"

echo "==> [5/9] Menyiapkan Python venv worker..."
if [[ ! -x "${APP_DIR}/worker/.venv/bin/python" ]]; then
  sudo -H -u kickodds python3 -m venv "${APP_DIR}/worker/.venv"
fi
sudo -H -u kickodds "${APP_DIR}/worker/.venv/bin/pip" install --quiet --upgrade pip
sudo -H -u kickodds "${APP_DIR}/worker/.venv/bin/pip" install --quiet -r "${APP_DIR}/worker/requirements.txt"

echo "==> [6/9] Menyiapkan database SQLite (${DB_PATH})..."
WORKER_SYNC_WARN="false"
if [[ ! -f "${DB_PATH}" ]]; then
  if [[ "${MIGRATE_SUPABASE}" == "true" ]]; then
    echo "    Menarik histori dari Supabase sekali ke ${DB_PATH}..."
    (
      cd "${APP_DIR}/worker"
      sudo -H -u kickodds env \
        KICKODDS_DB_PATH="${DB_PATH}" \
        KICKODDS_FORCE_IPV4=1 \
        SUPABASE_URL="${MIGRATE_SUPABASE_URL}" \
        SUPABASE_SERVICE_ROLE_KEY="${MIGRATE_SUPABASE_SERVICE_ROLE_KEY}" \
        "${APP_DIR}/worker/.venv/bin/python" state.py
    )
  else
    echo "    Menginisialisasi skema SQLite awal..."
    (
      cd "${APP_DIR}/worker"
      sudo -H -u kickodds env KICKODDS_DB_PATH="${DB_PATH}" \
        "${APP_DIR}/worker/.venv/bin/python" -c "from db import init_db; init_db()"
    )
  fi
else
  echo "    Database ${DB_PATH} sudah ada; melanjutkan sinkronisasi data terbaru."
fi

BT_COUNT="$(sqlite3 "${DB_PATH}" "SELECT COUNT(*) FROM backtest_results;" 2>/dev/null || echo 0)"
if [[ "${BT_COUNT}" -gt 0 ]]; then
  INIT_MODE="full"
else
  INIT_MODE="seed"
fi
echo "    Menjalankan sinkronisasi worker awal (mode: ${INIT_MODE})..."
if ! sudo -H -u kickodds "${APP_DIR}/deploy/scripts/run_worker.sh" "${INIT_MODE}"; then
  WORKER_SYNC_WARN="true"
  echo "    PERINGATAN: Sinkronisasi worker awal (${INIT_MODE}) gagal menghubungi sumber eksternal." >&2
  echo "    Melanjutkan build web & konfigurasi HTTPS agar situs tetap aktif; timer kickodds-update akan mencoba ulang otomatis." >&2
fi

echo "==> [7/9] Build aplikasi web Next.js..."
(
  cd "${APP_DIR}/web"
  sudo -H -u kickodds npm ci --no-audit --no-fund
  sudo -H -u kickodds env \
    NODE_OPTIONS="--max-old-space-size=1280" \
    KICKODDS_DB_PATH="${DB_PATH}" \
    npm run build
)

echo "==> [8/9] Memasang service & timer systemd + Caddy HTTPS (${DOMAIN})..."
cp "${APP_DIR}/deploy/systemd/"kickodds-*.service /etc/systemd/system/
cp "${APP_DIR}/deploy/systemd/"kickodds-*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now kickodds-web.service
systemctl restart kickodds-web.service
systemctl enable --now \
  kickodds-update.timer \
  kickodds-lineups.timer \
  kickodds-backtest.timer \
  kickodds-backup.timer

if ss -tulpn 2>/dev/null | grep -qE ':(80|443)\b' && ! systemctl is-active --quiet caddy; then
  echo "    Port 80/443 sudah dipakai proxy lain; melewati konfigurasi caddy.service bawaan."
else
  sed "s#__DOMAIN__#${DOMAIN}#g" "${APP_DIR}/deploy/Caddyfile.template" > /etc/caddy/Caddyfile
  caddy validate --config /etc/caddy/Caddyfile >/dev/null
  systemctl enable --now caddy
  systemctl reload caddy
fi

echo "==> [9/9] Memverifikasi /api/health..."
HEALTH_OK="false"
for _ in $(seq 1 15); do
  if HEALTH_OUT="$(curl -fsS http://127.0.0.1:3000/api/health 2>/dev/null)"; then
    HEALTH_OK="true"
    break
  fi
  sleep 1
done

if [[ "${HEALTH_OK}" == "true" ]]; then
  echo "    OK: ${HEALTH_OUT}"
else
  echo "    PERINGATAN: /api/health belum merespons 200 dalam 15 detik. Cek log:" >&2
  echo "    journalctl -u kickodds-web -n 50 --no-pager" >&2
fi

cat <<EOF

============================================================
KickOdds selesai dipasang di VPS!
URL       : https://${DOMAIN}
Database  : ${DB_PATH} (SQLite WAL lokal)
Timer     :
  - kickodds-lineups.timer  (tiap 15 menit: lineup & skor live)
  - kickodds-update.timer   (tiap 3 jam: jadwal, berita, prediksi, evaluasi)
  - kickodds-backtest.timer (tanggal 1 tiap bulan)
  - kickodds-backup.timer   (harian 02:15 UTC -> ${APP_DIR}/backups)

Cek status cepat:
  systemctl status kickodds-web
  systemctl list-timers 'kickodds-*'
  curl -s https://${DOMAIN}/api/health
============================================================
EOF

if [[ "${WORKER_SYNC_WARN}" == "true" ]]; then
  echo
  echo "CATATAN: Sync data awal belum selesai karena kendala sumber eksternal."
  echo "Coba jalankan manual: sudo -H -u kickodds /opt/kickodds/deploy/scripts/run_worker.sh full"
fi
