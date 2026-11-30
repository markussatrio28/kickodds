# KickOdds — Analisis & Prediksi Pertandingan Sepak Bola Eropa (Rp0/bln)

Aplikasi web responsif (laptop & ponsel, PWA) untuk menampilkan **jadwal pertandingan dalam WIB** beserta **probabilitas Menang / Seri / Kalah**, **distribusi prediksi skor**, **perbandingan kekuatan tim**, dan **alasan berbasis data & riset berita terverifikasi** untuk 8 kompetisi besar Eropa:

`UCL` · `UEL` · `UECL` · `EPL` · `Bundesliga` · `Ligue 1` · `Serie A` · `La Liga`

> **Non-Taruhan:** Murni alat analisis & informasi. Tidak ada odds bandar, tidak ada iklan/afiliasi judi, gratis, dan tanpa login.

---

## Arsitektur (v3)

- **Frontend (`web/`)**: Next.js 15 (App Router), Tailwind CSS v4, Lucide Icons, PWA (`manifest.json` + `sw.js`).
  - Pengelompokan jadwal per Tanggal WIB → per Kompetisi (bisa di-collapse).
  - Filter cepat **🔥 Keyakinan Tinggi (≥ 60%)** & **⭐ Tim Favorit** (`localStorage`, tanpa login).
  - Grafik **Perbandingan Kekuatan Data** (Elo, xG Model, Poin 5 Laga, Produktivitas Gol, Klasemen) & matriks distribusi skor.
  - Skeleton loading & error boundary bawaan.
- **Worker & Mesin Prediksi (`worker/`)**: Python 3.10+
  - **Lapis 1 (Statistik Mendalam)**: Model **Dixon-Coles** (Kandang/Tandang terpisah) + **Club Elo** dinamis atas **9.700+ laga** (10 liga Eropa OpenFootball CC0 + seluruh laga selesai musim 2025–2027 ESPN termasuk UCL/UEL/UECL) + **Form 5 Laga Disesuaikan Kekuatan Lawan** (*Points Above Expectation* & xG berbasis tembakan) + atmosfer kandang malam Eropa + deteksi rotasi lineup resmi + cedera/skorsing.
  - **Lapis 2 (Riset Kualitatif)**: Ekstraksi isu dari media olahraga whitelist (BBC Sport, The Guardian, Sky Sports, ESPN FC, GOAL). Otomatis memakai **Gemini API** jika `GEMINI_API_KEY` diisi, atau fallback **NLP deterministik** (Rp0 tanpa key). Dibatasi ketat **±15% λ** & wajib sitasi URL valid.
  - **Lapis 3 (Kalibrasi & Evaluasi)**: *Temperature scaling* (`T = 1,12`), backtest walk-forward 5.600+ laga (2023–2027) lengkap per tingkat keyakinan, serta evaluasi otomatis setiap laga selesai.
- **Database**: Dual-adapter **Supabase PostgreSQL** (via PostgREST, tanpa library tambahan) dengan fallback **SQLite lokal** (`data/kickodds.db`).
- **Otomasi (`.github/workflows/`)**: `update_all.yml` (tiap 3 jam) dan `backtest.yml` (bulanan). Wajib mengisi GitHub Actions Secrets: `SUPABASE_URL` dan `SUPABASE_SERVICE_ROLE_KEY` (opsional `GEMINI_API_KEY`).

## Cara Menjalankan Lokal

```powershell
# 1. Jalankan unit test & pipeline lengkap (+ sync ke Supabase bila .env terisi)
cd D:\KickOdds\worker
python tests\test_pipeline.py -v
python run_all.py --force

# 2. Jalankan web app
cd D:\KickOdds\web
npm run dev
```
