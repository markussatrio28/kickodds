# Panduan Deploy KickOdds di VPS Ubuntu 24.04 (Full Mandiri)

Panduan ini menjalankan **web Next.js**, **worker update 24 jam**, **database SQLite lokal** (`/opt/kickodds/data/kickodds.db`), dan **HTTPS otomatis via Caddy** di satu VPS Ubuntu 24.04 (RAM 2 GB). Setelah berjalan, aplikasi tidak bergantung pada Supabase maupun GitHub Actions.

## 1. Arahkan DNS Domain / Subdomain ke IP VPS

Di panel DNS domain Anda (Cloudflare, Niagahoster, Rumahweb, Namecheap, dll.), buat record:

- **Type:** `A`
- **Name:** `kickodds` (untuk `kickodds.domainanda.com`) atau `@` (untuk domain utama)
- **Value:** IPv4 VPS Anda
- **Proxy (jika pakai Cloudflare):** matikan dulu (DNS Only / awan abu-abu) saat awal supaya Caddy bisa menerbitkan sertifikat Let's Encrypt di port 80/443.

## 2. Jalankan Installer 1-Perintah di VPS

Masuk ke VPS lewat SSH, lalu clone repo ke `/opt/kickodds`:

```bash
sudo git clone https://github.com/markussatrio28/kickodds.git /opt/kickodds
cd /opt/kickodds
```

Pilih salah satu mode install berikut:

### Opsi A — Bawa seluruh histori 3 minggu dari Supabase (disarankan)
Menarik 322 laga, 1.634 prediksi, dan 115 evaluasi dari Supabase sekali saja ke `/opt/kickodds/data/kickodds.db`, lalu setelah itu jalan 100% mandiri di VPS:

```bash
sudo bash deploy/install_vps.sh \
  --domain kickodds.domainanda.com \
  --gemini-key "GEMINI_API_KEY_ANDA" \
  --migrate-supabase
```

Installer akan meminta `SUPABASE_URL` dan `SUPABASE_SERVICE_ROLE_KEY` sekali saja (keduanya tidak disimpan ke konfigurasi VPS).

### Opsi B — Mulai database baru di VPS (tanpa Supabase)
```bash
sudo bash deploy/install_vps.sh \
  --domain kickodds.domainanda.com \
  --gemini-key "GEMINI_API_KEY_ANDA"
```

*(Parameter `--gemini-key` bersifat opsional; jika dikosongkan, riset berita memakai mode kata kunci lokal.)*

## 3. Jadwal Update Otomatis 24 Jam

Installer mengaktifkan 4 timer `systemd` (semua penulisan ke SQLite dikunci dengan `flock` supaya tidak pernah tabrakan):

| Timer | Jadwal | Tugas |
|---|---|---|
| `kickodds-lineups.timer` | Tiap 15 menit (`:15, :30, :45`) | Cek lineup resmi jelang kickoff & skor live |
| `kickodds-update.timer` | Tiap 3 jam | Jadwal 8 liga, berita whitelist, prediksi baru, evaluasi laga selesai |
| `kickodds-backtest.timer` | Tanggal 1 tiap bulan (03:30 UTC) | Hitung ulang backtest 3 musim |
| `kickodds-backup.timer` | Harian (02:15 UTC) | Backup online SQLite terkompresi ke `/opt/kickodds/backups/` (simpan 14 hari) |

## 4. Matikan Cron Lama di GitHub Actions (Opsional)

Setelah `https://kickodds.domainanda.com/api/health` mengembalikan `{"status":"ok","data_source":"sqlite",...}`, Anda bisa menonaktifkan workflow `KickOdds — Update and imminent lineups` dan `KickOdds — Monthly 3-Season Backtest` di tab **Actions** GitHub (`...` -> **Disable workflow**) supaya tidak ada email error cron lama dari Supabase.

## 5. Perintah Operasional Harian

```bash
# Cek status web & semua timer
systemctl status kickodds-web caddy
systemctl list-timers 'kickodds-*'

# Cek log update terakhir
journalctl -u kickodds-update -n 50 --no-pager
journalctl -u kickodds-lineups -n 30 --no-pager
journalctl -u kickodds-web -n 50 --no-pager

# Jalankan update manual kapan saja
sudo -H -u kickodds /opt/kickodds/deploy/scripts/run_worker.sh full

# Perbarui kode dari GitHub di kemudian hari
sudo bash /opt/kickodds/deploy/update_vps.sh

# Aktifkan mode mirror otomatis Supabase -> SQLite lokal (jika IP VPS diblokir CDN ESPN)
sudo bash /opt/kickodds/deploy/update_vps.sh --enable-supabase-mirror

# Ubah GEMINI_API_KEY nanti
sudo nano /etc/kickodds/worker.env
```
