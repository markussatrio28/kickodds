import Link from "next/link";
import { Activity, ArrowRight, BarChart3, Clock } from "lucide-react";
import { ScheduleClient } from "@/components/ScheduleClient";
import { getAllMatches, getBacktestResults, getLatestPipelineSync } from "@/lib/db";
import { formatWibTimestamp, getWibDateKey } from "@/lib/time";

export const revalidate = 300; // ISR 5 menit (PRD §10)

export default async function HomePage() {
  const [matches, latestSync, backtests] = await Promise.all([
    getAllMatches(),
    getLatestPipelineSync(),
    getBacktestResults(),
  ]);
  const todayWibKey = getWibDateKey(new Date());
  const overallBt = backtests.find((b) => b.competition_code === "ALL");

  const upcomingCount = matches.filter((m) => getWibDateKey(m.kickoff_utc) >= todayWibKey).length;

  return (
    <div className="space-y-6">
      {/* Compact Hero Summary */}
      <section className="rounded-2xl border border-slate-800/90 bg-gradient-to-br from-[#111A2E] via-[#0F172A] to-[#0B1120] p-5 sm:p-6">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1.5 max-w-2xl">
            <h1 className="text-xl sm:text-2xl font-extrabold tracking-tight text-white">
              Jadwal & Prediksi Sepak Bola Eropa{" "}
              <span className="text-sky-400">Berbasis Data</span>
            </h1>
            <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
              Peluang Menang/Seri/Kalah, prediksi skor, dan alasan transparan untuk 8 kompetisi besar
              (UCL, UEL, UECL, EPL, Bundesliga, Ligue 1, Serie A, La Liga) — semua dalam{" "}
              <strong className="text-white">WIB</strong>.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <div className="rounded-xl border border-slate-800 bg-slate-900/80 px-3.5 py-2 text-center">
              <p className="text-[10px] uppercase tracking-wider text-slate-400">Laga Mendatang</p>
              <p className="font-mono text-lg font-extrabold text-sky-400">{upcomingCount}</p>
            </div>
            {overallBt && (
              <Link
                href="/track-record"
                className="group rounded-xl border border-emerald-500/25 bg-emerald-500/10 px-3.5 py-2 text-center hover:border-emerald-400/50 transition-colors"
              >
                <p className="text-[10px] uppercase tracking-wider text-emerald-300/90 flex items-center gap-1 justify-center">
                  <BarChart3 className="h-3 w-3" /> Backtest 3 Musim
                </p>
                <p className="font-mono text-lg font-extrabold text-emerald-300">
                  {overallBt.accuracy_1x2.toFixed(1)}%{" "}
                  <span className="text-[10px] font-normal text-slate-300">
                    (Brier {overallBt.brier_score.toFixed(3)})
                  </span>
                </p>
              </Link>
            )}
          </div>
        </div>

        <div className="mt-4 pt-3 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <Activity className="h-3.5 w-3.5 text-emerald-400" />
            Model Hybrid: Dixon-Coles + Club Elo + 5 Laga Terakhir + Skuad + Riset Berita Terverifikasi
          </span>
          <div className="flex items-center gap-3">
            {latestSync && (
              <span className="inline-flex items-center gap-1 font-mono text-slate-400">
                <Clock className="h-3 w-3" />
                Update: {formatWibTimestamp(latestSync)}
              </span>
            )}
            <Link
              href="/about"
              className="inline-flex items-center gap-1 font-semibold text-sky-400 hover:underline"
            >
              Cara kerja <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
        </div>
      </section>

      <ScheduleClient matches={matches} todayWibKey={todayWibKey} />
    </div>
  );
}
