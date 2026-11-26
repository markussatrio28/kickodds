# KickOdds — Aplikasi Web Prediksi Pertandingan Sepak Bola (Rp0/bln)

Aplikasi web responsif (laptop & ponsel, PWA) untuk menampilkan **jadwal pertandingan mendatang dalam WIB** beserta **prediksi Menang / Seri / Kalah**, **prediksi skor**, dan **alasan berbasis data & riset berita terverifikasi** untuk 8 kompetisi besar Eropa:

`UCL` · `UEL` · `UECL` · `EPL` · `Bundesliga` · `Ligue 1` · `Serie A` · `La Liga`

> **Non-Taruhan:** Murni alat analisis & informasi. Tidak ada odds bandar, tidak ada iklan/afiliasi judi, gratis, dan tanpa login.

---

## Arsitektur

- **Frontend (`web/`)**: Next.js 15 (App Router), Tailwind CSS v4, Lucide Icons, PWA (`manifest.json` + `sw.js`), lencana tim SVG bebas hak cipta (inisial + warna klub), bendera negara SVG (domain publik).
- **Worker & Model (`worker/`)**: Python 3.10+
  - **Lapis 1 (Statistik)**: Model **Dixon-Coles** bivariate Poisson + **Club Elo** dinamis + form 5 laga terakhir + H2H + klasemen + jeda istirahat + cedera/skorsing.
  - **Lapis 2 (Riset Kualitatif)**: Ekstraksi isu dari media olahraga whitelist (BBC Sport, The Guardian, Sky Sports, ESPN FC, dll.). Otomatis memakai **Gemini API** jika `GEMINI_API_KEY` diisi, atau fallback **NLP deterministik** (Rp0 tanpa key). Penyesuaian dibatasi **±15% λ** dan wajib sitasi URL valid.
  - **Lapis 3 (Evaluasi & Backtest)**: Uji walk-forward 3 musim (5.000+ laga OpenFootball CC0) + evaluasi otomatis setiap laga selesai.
- **Database**: SQLite lokal (`data/kickodds.db`) untuk jalan instan 100% gratis tanpa konfigurasi; skema PostgreSQL + RLS read-only publik siap deploy di `supabase/migrations/001_initial_schema.sql`.
- **Otomasi (`.github/workflows/`)**: 5 cron job GitHub Actions (`fixtures`, `squads_news`, `predict`, `lineups`, `evaluate`).

## Cara Menjalankan Lokal

### 1. Jalankan Worker (ambil data live + backtest + buat prediksi)
```powershell
cd D:\KickOdds\worker
pip install -r requirements.txt
python run_all.py
```

### 2. Jalankan Unit Test Worker
```powershell
cd D:\KickOdds\worker
python tests\test_pipeline.py -v
```

### 3. Jalankan Web App (Next.js)
```powershell
cd D:\KickOdds\web
npm install
npm run dev
```
Buka `http://localhost:3000` di laptop atau ponsel.

## Deploy Gratis (Rp0/bulan)
1. Buat project gratis di **Supabase** dan jalankan `supabase/migrations/001_initial_schema.sql`.
2. Push repo ke **GitHub** (repo publik = menit GitHub Actions gratis tanpa batas), isi Secrets `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, dan opsional `GEMINI_API_KEY` (free tier).
3. Deploy folder `web/` ke **Vercel Hobby** atau **Cloudflare Pages**.
