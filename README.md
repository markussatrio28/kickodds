# KickOdds — Analisis pertandingan sepak bola

Jadwal WIB, probabilitas 1X2, skor model, dan konteks berita untuk UCL, UEL, UECL, EPL, Bundesliga, Ligue 1, Serie A, dan La Liga. Alat informasi, bukan jaminan hasil atau layanan taruhan.

## Stack

- `web/`: Next.js App Router, React, Tailwind CSS, SQLite atau Supabase REST.
- `worker/`: Python, Dixon–Coles, Elo, form historis, riset berita opsional.
- SQLite merupakan state kerja. Runner GitHub yang baru memulihkan state dari Supabase sebelum memproses data. Database/prediksi bukan cache yang boleh hilang.
- Web memilih Supabase jika konfigurasinya lengkap; jika tidak, SQLite. Kegagalan cloud **tidak** otomatis memakai data lokal lama.

## Batas validasi model

Evaluasi prospektif hanya menggunakan prediksi yang benar-benar direkam **sebelum kickoff**. Backfill bukan prediksi pra-laga. Metrik lama dari versi sebelum perbaikan audit tidak dapat dijadikan bukti akurasi live.

Backtest menguji komponen numerik yang dapat direkonstruksi dari histori. Berita, roster cedera, dan waktu penerbitan lineup historis tidak lengkap; backtest bukan validasi semua fitur produksi. Temperatur tetap bukan hasil optimasi holdout. Jangan mengklaim zero leakage atau akurasi tertentu tanpa snapshot dan evaluasi baru.

Ekstraksi cedera dari headline dinonaktifkan: nama klub, pelatih, berita pemulihan, dan negasi bukan status pemain terverifikasi. Berita tetap dapat ditampilkan sebagai berita.

## Verifikasi offline

```bash
cd worker
python tests/run_offline.py
cd ../web
npm ci
npm test
npm run lint
npm run build
npm audit --omit=dev --audit-level=high
```

Build melakukan pembacaan data saat prerender. Untuk build tanpa layanan cloud, kosongkan/override seluruh `SUPABASE_*` dan `NEXT_PUBLIC_SUPABASE_*` terkait, serta gunakan `KICKODDS_DB_PATH` salinan pengujian. CI quality tidak memakai secrets produksi.

## Menjalankan lokal

```bash
cd web
npm run dev
```

Konfigurasi contoh: `.env.example`. Rahasia worker hanya di lingkungan server/GitHub Secrets. Jangan memakai service-role/secret key sebagai variabel `NEXT_PUBLIC_*`.

**Perintah di bawah mengambil data eksternal dan dapat menulis Supabase bila kredensial tersedia. Bukan perintah test. Jalankan setelah migrasi dan backup selesai.**

```bash
cd worker
python run_all.py --skip-backtest
python run_all.py --lineups-only
```

Mode lineup memperbarui status dan lineup menjelang kickoff, tanpa backtest penuh. GitHub schedule best-effort, bukan real-time. Frekuensi lebih rapat dapat memakai kuota Actions/API; biaya nol tidak dijamin.

## State, migrasi, dan pemulihan

Baca [`docs/AUDIT-IMPLEMENTATION.md`](docs/AUDIT-IMPLEMENTATION.md) sebelum rollout. Migrasi baru wajib diterapkan dan diverifikasi di staging sebelum worker baru diaktifkan. Sync baru harus gagal jika RPC/skema belum sesuai—jangan mengembalikan mode upsert lama untuk melewati error.

```bash
cd worker
# Inspect saja; tidak menulis DB.
python repair_data.py
# Membuat salinan terkoreksi; sumber tetap arsip asli. Output harus belum ada.
python repair_data.py --source ../data/kickodds.db --output ../data/kickodds-corrected.db
```

Repair mengeluarkan H2H tanggal sama/masa depan, availability tanpa provenance, evaluasi pascakickoff, dan backtest versi lama dari salinan. Prediksi mentah tetap disimpan. Salinan **tidak otomatis** menggantikan database aktif atau disinkronkan ke cloud.

`state.py` hanya memulihkan ke path baru. DB lokal berisi perubahan belum tersinkron tidak boleh ditimpa dengan snapshot cloud. Gunakan `KICKODDS_DB_PATH` baru, simpan DB asli, dan rekonsiliasi manual. `--bootstrap` hanya untuk proyek cloud yang benar-benar kosong pada setup pertama.

## Otomasi

- `quality.yml`: unit test, web regression, lint, build, dependency audit pada PR/push.
- `update_all.yml`: update penuh setiap tiga jam; refresh ringan di slot sela. Kedua jalur tetap prospektif.
- `backtest.yml`: backtest bulanan.
- Semua penulis memakai concurrency group bersama. Jika sync gagal, artifact state disimpan untuk pemulihan manual; jangan diabaikan lalu dianggap seluruh run sudah dipublikasikan.
