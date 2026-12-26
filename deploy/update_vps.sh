#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/opt/kickodds"
DB_PATH="${APP_DIR}/data/kickodds.db"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Jalankan dengan sudo: sudo bash /opt/kickodds/deploy/update_vps.sh" >&2
  exit 1
fi

echo "==> [1/5] Menarik kode terbaru dari Git..."
sudo -H -u kickodds git -C "${APP_DIR}" pull --ff-only
chmod +x "${APP_DIR}/deploy/scripts/"*.sh "${APP_DIR}/deploy/"*.sh

if [[ -f /etc/kickodds/worker.env ]] && ! grep -q '^KICKODDS_FORCE_IPV4=' /etc/kickodds/worker.env; then
  echo 'KICKODDS_FORCE_IPV4=1' >> /etc/kickodds/worker.env
fi

echo "==> [2/5] Memperbarui dependensi Python worker..."
sudo -H -u kickodds "${APP_DIR}/worker/.venv/bin/pip" install --quiet -r "${APP_DIR}/worker/requirements.txt"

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
