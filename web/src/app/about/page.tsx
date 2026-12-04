import { Cpu, Database, Scale, ShieldCheck } from "lucide-react";

export default function AboutPage() {
  return (
    <div className="max-w-4xl mx-auto space-y-8">
      <div>
        <h1 className="text-2xl font-extrabold text-white">Tentang KickOdds & Metodologi</h1>
        <p className="mt-1.5 text-sm text-slate-300 leading-relaxed">
          KickOdds adalah aplikasi web gratis tanpa login untuk memantau jadwal 8 kompetisi besar Eropa
          dalam WIB sekaligus memahami peluang Menang/Seri/Kalah, prediksi skor, dan alasan di baliknya.
        </p>
      </div>

      {/* 3-Layer Methodology */}
      <section className="rounded-2xl border border-slate-800 bg-[#111827] p-6 space-y-4">
        <h2 className="text-base font-bold text-white flex items-center gap-2">
          <Cpu className="h-4 w-4 text-sky-400" />
          Bagaimana Prediksi Dihitung? (Pendekatan Hybrid 3 Lapis)
        </h2>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs leading-relaxed">
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-1.5">
            <span className="font-mono text-[11px] font-bold text-sky-400">LAPIS 1 · STATISTIK</span>
            <h3 className="text-sm font-bold text-white">Dixon-Coles + Club Elo</h3>
            <p className="text-slate-300">
              Menghitung ekspektasi gol (λ) masing-masing tim berdasarkan kekuatan serang/bertahan
              kandang &amp; tandang terpisah, rating Club Elo dinamis, produktivitas gol &amp; xG
              berbasis tembakan (5 laga terakhir), klasemen, H2H, jeda istirahat, dan rotasi lineup resmi. Fitur cedera/skorsing belum diaktifkan tanpa provenance roster/status.
            </p>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-1.5">
            <span className="font-mono text-[11px] font-bold text-orange-400">LAPIS 2 · RISET BERITA</span>
            <h3 className="text-sm font-bold text-white">Konteks Kualitatif Bersumber</h3>
            <p className="text-slate-300">
              Memindai berita 7 hari terakhir khusus dari media olahraga terpercaya (BBC Sport, The
              Guardian, Sky Sports, ESPN, dll.) untuk menangkap isu pelatih, cedera baru, moral tim,
              dan motivasi. Penyesuaian dibatasi ketat maksimal ±15% dan wajib disertai link sumber.
            </p>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-1.5">
            <span className="font-mono text-[11px] font-bold text-emerald-400">LAPIS 3 · KALIBRASI</span>
            <h3 className="text-sm font-bold text-white">Matriks Skor & Evaluasi Jujur</h3>
            <p className="text-slate-300">
              Membentuk matriks skor adaptif hingga massa ekor Poisson di bawah toleransi, dengan koreksi skor rendah Dixon-Coles untuk
              menghasilkan 1X2 (total 100%) dan 3 prediksi skor paling mungkin. Hanya snapshot yang direkam sebelum kickoff boleh dievaluasi. Backtest komponen numerik belum memvalidasi seluruh fitur produksi.
            </p>
          </div>
        </div>
      </section>

      {/* Sources & Copyright */}
      <section className="rounded-2xl border border-slate-800 bg-[#111827] p-6 space-y-4">
        <h2 className="text-base font-bold text-white flex items-center gap-2">
          <Database className="h-4 w-4 text-sky-400" />
          Sumber Data Gratis & Kebijakan Aset Visual
        </h2>
        <ul className="space-y-2 text-xs sm:text-sm text-slate-300 list-disc pl-5">
          <li>
            <strong>Jadwal, Klasemen, Form 5 Laga, & Lineup:</strong> Endpoint publik ESPN Soccer untuk
            8 kompetisi (UCL, UEL, UECL, EPL, Bundesliga, Ligue 1, Serie A, La Liga).
          </li>
          <li>
            <strong>Data Historis 3 Musim (Backtest):</strong> OpenFootball (CC0 / Public Domain)
            mencakup 5.000+ pertandingan liga top Eropa musim 2023–2026.
          </li>
          <li>
            <strong>Berita & Isu Tim:</strong> RSS resmi & ringkasan singkat dengan link kembali ke
            sumber asli (BBC Sport, The Guardian, Sky Sports, ESPN FC, dan situs resmi liga).
          </li>
          <li>
            <strong>Lencana Tim & Bendera (Bebas Hak Cipta):</strong> Logo klub dan liga resmi adalah
            merek dagang berhak cipta, sehingga KickOdds menggunakan lencana SVG buatan sendiri
            berdasarkan inisial & warna khas klub, serta bendera negara SVG (domain publik).
          </li>
        </ul>
      </section>

      {/* Disclaimer */}
      <section className="rounded-2xl border border-amber-500/25 bg-amber-500/5 p-6 space-y-3">
        <h2 className="text-base font-bold text-amber-300 flex items-center gap-2">
          <Scale className="h-4 w-4" />
          Prinsip Non-Taruhan & Disclaimer
        </h2>
        <p className="text-xs sm:text-sm text-slate-200 leading-relaxed">
          Sepak bola bersifat probabilistik — tim dengan peluang 70% tetap akan gagal menang sekitar 3
          kali dari setiap 10 pertandingan. KickOdds dibuat <strong>murni sebagai alat analisis dan
          hiburan</strong>, tidak menampilkan odds bandar, tidak memiliki afiliasi taruhan, dan tidak
          memberikan jaminan hasil.
        </p>
        <p className="text-xs text-slate-400 flex items-center gap-1.5">
          <ShieldCheck className="h-4 w-4 text-emerald-400" />
          Tanpa login · Tanpa pengumpulan data pribadi · Biaya akses Rp0.
        </p>
      </section>
    </div>
  );
}
