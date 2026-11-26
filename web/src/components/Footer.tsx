import Link from "next/link";
import { ShieldAlert } from "lucide-react";

export function Footer() {
  return (
    <footer className="mt-12 border-t border-slate-800/80 bg-[#070A12] pb-20 md:pb-8">
      <div className="mx-auto max-w-6xl px-4 py-8">
        <div className="rounded-xl border border-amber-500/20 bg-amber-500/5 p-4 text-xs leading-relaxed text-slate-300 flex gap-3 items-start">
          <ShieldAlert className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
          <p>
            <strong className="text-amber-300">Disclaimer:</strong> Prediksi bersifat probabilistik dan
            hanya untuk informasi/hiburan. Tidak ada hasil yang dijamin. Aplikasi ini murni alat analisis
            data sepak bola dan <strong>tidak terkait dengan aktivitas taruhan dalam bentuk apa pun</strong>.
          </p>
        </div>

        <div className="mt-5 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 text-xs text-slate-400">
          <div>
            <span className="font-semibold text-slate-200">KickOdds</span> · 8 Kompetisi Besar Eropa (UCL,
            UEL, UECL, EPL, Bundesliga, Ligue 1, Serie A, La Liga) · Semua jam dalam WIB (UTC+7).
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <span>Sumber: ESPN, OpenFootball (CC0), BBC Sport, The Guardian, Sky Sports</span>
            <Link href="/about" className="text-sky-400 hover:underline">
              Metodologi & Atribusi
            </Link>
          </div>
        </div>
      </div>
    </footer>
  );
}
