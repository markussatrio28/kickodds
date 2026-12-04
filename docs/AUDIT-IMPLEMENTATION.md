# Implementasi audit KickOdds

Baseline: `09172ab`. Perubahan belum di-commit. Tidak ada deploy, pipeline olahraga penuh, atau penulisan DB produksi. Skema remote telah diterapkan hanya pada proyek terpisah `kickodds-staging`; hasil dan batas pengujian hosted tercatat di [STAGING-VALIDATION.md](STAGING-VALIDATION.md).

## Hasil verifikasi lokal

- Python: 91 test lulus (`python worker/tests/run_offline.py`), tanpa load `.env` dan dengan socket diblokir. Restore juga diuji dengan ID prediksi tidak berurutan (41/107), faktor ID 203, relasi evaluasi, `foreign_key_check`, serta resubmission payload tanpa perubahan melalui transport HTTP mock.
- Web: 9 assertion adapter DB lulus; Node test runner 10 entry lulus (termasuk harness DB dan helper, bukan 10 assertion total).
- ESLint `--max-warnings=0`, TypeScript, dan Next.js production build lulus.
- `npm audit --json`: 0 advisory, termasuk dev dependencies, saat pemeriksaan.
- SQL: 10 kelompok assertion lulus pada PGlite 0.3.14: retry ID, immutable payload, rollback faktor, latest pre-kickoff, tombstone scoped, privilege/RLS, koreksi fixture, job retry key. Ini bukan pengujian PostgREST atau Supabase hosted.
- Edge headless, 390 x 844, lima halaman: `/`, `/about`, `/track-record`, `/competition/EPL`, `/match/espn_401879221`: HTTP 200, tanpa overflow dokumen, tanpa error JS, tanpa violation axe WCAG2 A/AA terdeteksi. Bukan sertifikasi aksesibilitas atau pengganti screen reader.
- Health salinan lama: HTTP 503 `degraded`, sesuai freshness job >12 jam. Storage hilang/rusak 503 diuji terpisah.
- DB asli diperiksa read-only: integrity `ok`; count tetap 761 prediksi, 102 evaluasi, 532 H2H, 29 availability, 24 backtest, sama baseline count. Raw prediksi tidak diubah pada DB asli.

## Review independen

Review `deleg_53c88d45` menemukan dua blocker replay: CLI belum membandingkan dengan prediksi tersimpan, dan validasi kronologis belum membandingkan confidence/knockout. Perbaikan `deleg_ce9a4c26` sudah diintegrasikan: pembanding output tersimpan dipakai bersama CLI/validator, semua field diuji mutasi, non-object archive ditolak. Parent memverifikasi 91 test lulus. Review `deleg_8117d94e` terputus tanpa verdict. Review pengganti `deleg_f082c613` lulus: kedua blocker dan malformed-object handling tertutup; 91 test offline lulus. Parent memverifikasi hash kedua file sama dengan versi ditinjau. Review tidak menemukan blocker pada privasi arsip, holdout-label split, incremental checkpoint/inflight, ID mapping, atau restore; ini bukan persetujuan patch keseluruhan.

Review ulang `deleg_57e1aa32` lulus untuk empat blocker: arsip immutable saat koreksi fixture, eligibility seluruh selector, publikasi job readiness, dan tombstone team_form; runner lineup juga lulus. Parent memverifikasi SHA256 tujuh file produksi sama dengan versi yang ditinjau. Tidak ada security_concerns atau logic_errors dalam scope review ini; bukan persetujuan seluruh aplikasi atau rollout cloud. Saran non-blocking: permanenkan matriks tambahan marker/reingest, source exclusion dua adapter, tombstone unrelated row, serta retry job upsert.

## Status tiap temuan

`Lokal` berarti patch dan regresi lokal tersedia, bukan sudah aktif di cloud. `Batas` berarti risiko dikurangi tetapi pekerjaan lanjutan masih eksplisit.

| ID | Status | Perubahan / batas |
|---|---|---|
| F01 | Lokal | Evaluator memilih snapshot terakhir sebelum kickoff; tanpa kandidat, tidak ada metrik. Live/backfill tidak dipublikasikan predictor. Web menolak metrik invalid. |
| F02 | Lokal | Target event, future H2H dan date-only hari sama ditolak ingestion; predictor menolak seluruh hari target konservatif. Repair copy membersihkan legacy. Event ID digunakan untuk validasi tetapi belum disimpan sebagai kolom H2H tersendiri. |
| F03 | Lokal, fitur dihentikan | Regex availability tidak menulis status pemain; predictor dan web tidak menggunakan legacy availability. |
| F04 | Lokal, fitur dihentikan | Berita lama tidak menyegarkan cedera. Snapshot roster/effective status/expiry terstruktur belum dibangun. |
| F05 | Lokal, staging wajib | Prediksi baru menyimpan fitted state, resolved features, request/raw response LLM dan provenance atomik; replay numerik/conclusion offline. Arsip privat ikut sync/restore exact TEXT/SHA256. Input historis lama tidak tersedia; tidak direkayasa. Replay bukan refit atau regenerasi LLM. |
| F06 | Lokal | Rotasi hanya membandingkan pertandingan sebelum target. |
| F07 | Alat lokal tersedia, validasi nyata tertunda | Production/replay memakai predict_snapshot sama; validasi snapshot kronologis dan fit temperatur training-only tersedia. DB lama: 102 finished, 21 no-history, 81 legacy nonreplayable, 0 replayable. Jadwal refit/full-feature historical reconstruction tetap belum terbukti; tidak ada klaim akurasi/temperatur tervalidasi. |
| F08 | Lokal, staging wajib | Cold runner restore Supabase paginated, ID dipertahankan, FK/integrity diperiksa; target existing ditolak. Writer diserialkan. Kegagalan sync menyimpan artifact untuk rekonsiliasi manual, bukan pemulihan otomatis state belum tersinkron. |
| F09 | Lokal, staging wajib | RPC transaksi memilih latest deterministik, partial unique index satu latest per match. |
| F10 | Lokal | urlsplit, http/https, hostname asli, userinfo/control ditolak. |
| F11 | Lokal | Offline HTML fallback navigation saja, bukan chunk/API/RSC; cache terbatas shell. |
| F12 | Lokal | Date range, order kickoff/id, pagination tahan server cap; list embed latest saja. Belum diuji terhadap layanan PostgREST nyata. |
| F13 | Lokal | Storage hilang/rusak 503; count HEAD cloud; freshness/status tiap job wajib, bukan sync success saja. |
| F14 | Lokal | Override PostCSS Next ke 8.5.34, Next tetap 15.5.29; build dan npm audit bersih tanpa forced major upgrade. |
| F15 | Lokal | Starter laga terakhir, bukan union dua laga. |
| F16 | Lokal | Matriks adaptif dengan toleransi massa ekor, bukan 0–6 tetap. |
| F17 | Lokal | Kalibrasi mulai nol, observasi sedikit diberi small_sample. |
| F18 | Lokal | Helper credential sama untuk seluruh RPC/upsert. |
| F19 | Lokal, staging wajib | Prediksi dan faktor atomik dalam RPC; job writer memakai concurrency bersama. Bukan satu transaksi global seluruh tabel. |
| F20 | Lokal, staging wajib | Tombstone natural key durable untuk H2H, form, availability, lineup, standings, backtest, evaluasi; delete hanya scope eksplisit, bukan absennya row pada snapshot parsial. |
| F21 | Lokal | Koreksi peserta/musim/kompetisi/kickoff memperbarui fixture, membersihkan turunan, menandai `ext_ids.prediction_valid_after`; payload prediksi arsip tetap, tidak diganti model_source. Semua selector menolak snapshot sebelum marker. |
| F22 | Lokal, batas | Sumber wajib gagal/malformed melempar error; ingestion mencatat ERROR dan pipeline tidak lanjut sync. Tidak ada live upstream test; ketersediaan aktual belum dibuktikan. |
| F23 | Lokal | Jalur 15 menit fixtures_only + imminent lineup tanpa standings/history enrichment. GitHub cron best-effort, bukan real-time. |
| F24 | Lokal, staging wajib | Hash/checkpoint per destination mengirim delta, cache remote ID, inflight durable memaksa replay aman setelah gagal; scoped batch 200. Restore tetap full lalu first-sync verifikasi. Scan/hash lokal tetap penuh; remote drift URL sama butuh invalidasi checkpoint; history/log bisa tumbuh. |
| F25 | Lokal, staging wajib | GRANT tabel/schema/sequence eksplisit; RLS tetap; RPC SECURITY INVOKER hanya service_role. |
| F26 | Lokal | Query berita filter tim/kompetisi/waktu sebelum pemilihan akhir; bukan 120 berita global dahulu. |
| F27 | Lokal | Cloud inner evaluations, pagination, validasi prediksi sebelum slice 60; timestamp diurutkan sebagai instant. SQLite memakai selector pra-kickoff yang sama. |
| F28 | Lokal | Teks slate-400, favorit terpisah link, aria-pressed, keyboard tab lengkap; axe lima halaman bersih pada fixture lokal. |
| F29 | Lokal, batas | Refresh route tiap menit hanya visible dan saat focus/visibility; label tanggal WIB dihitung server ulang. Cache server masih revalidate 300 detik, sehingga bukan update per menit end-to-end. |
| F30 | Lokal | POSTPONED eksplisit Ditunda, bukan countdown atau upcoming/live palsu. |
| F31 | Lokal | Lint noninteraktif dan CI Python/web/SQL/build/audit. Workflow hosted sendiri belum dieksekusi. |

## Rollout aman — checklist awal; progres aktual di STAGING-VALIDATION.md

1. Hentikan writer terjadwal, backup Supabase dan DB asli, simpan artifact run gagal. Jangan memulihkan cloud di atas SQLite dengan perubahan belum tersinkron.
2. Siapkan staging dengan snapshot representatif. Terapkan `supabase/migrations/20261202021129_immutable_snapshot_sync.sql`, lalu `supabase/migrations/20261202074655_prediction_input_sync.sql` melalui workflow migrasi proyek. Worker sekarang memerlukan sync schema version 2; archive schema version tetap 1. Jangan menerapkannya ulang sembarang: migrasi bukan idempotent.
3. Jalankan SQL harness dan pengujian PostgREST nyata di staging: pagination/filter JSONB, restore dua runner bersih, retry snapshot/faktor, RLS/grants, ID evaluasi dan marker koreksi fixture. PGlite tidak membuktikan layer API hosted atau concurrency nyata.
4. Untuk legacy lokal, `repair_data.py --source ... --output <path-baru>` membuat salinan terkoreksi. Simpan original. Review count/diff sebelum memilih salinan sebagai state aktif. Timestamp prediksi tidak dimundurkan. Prediksi legacy sebelum kickoff juga belum otomatis bebas fitur tercemar; jangan jadikan baseline akurasi baru.
5. Migrasi hanya menambah kontrak sync dan memperbaiki latest; bukan pembersihan menyeluruh data legacy remote. Rekonsiliasi remote vs archive lokal terlebih dahulu. Row historis yang sudah hilang karena unique match/version lama tidak dapat dibuat ulang dari cloud saja; gunakan arsip lokal asli bila tersedia. Konflik payload immutable harus diinvestigasi, bukan dilewati dengan overwrite.
6. Aktifkan worker baru setelah kontrak dan repair staging lulus. Verifikasi sync job states, health, satu latest, jumlah snapshot/faktor/evaluasi. Jalankan dua siklus dan uji recovery gagal sebelum schedule produksi.
7. Kumpulkan evaluasi prospektif model revisi. Jangan mengiklankan akurasi meningkat atau zero leakage dari unit test/backtest lama.

## Menjalankan SQL test lokal

Install hanya ke direktori scratch, bukan dependency aplikasi:

```bash
npm install --prefix <scratch>/kickodds-pg --no-save --no-audit --no-fund @electric-sql/pglite@0.3.14
PGLITE_MODULE=<scratch>/kickodds-pg/node_modules/@electric-sql/pglite/dist/index.js node worker/tests/sync_sql_audit.mjs
```

Gunakan path native Windows `C:/...` untuk Node. PostgreSQL role service_role dalam harness adalah BYPASSRLS seperti setup Supabase yang diuji. Tidak menggunakan credentials produksi.
