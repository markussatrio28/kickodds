import Link from "next/link";
import { ArrowRight, BarChart3, Clock, Flame } from "lucide-react";
import { ScheduleClient } from "@/components/ScheduleClient";
import { getAllMatches, getBacktestResults, getLatestPipelineSync } from "@/lib/db";
import { formatWibTimestamp, getWibDateKey } from "@/lib/time";

export const revalidate = 300;

export default async function HomePage() {
  const [matches, latestSync, backtests] = await Promise.all([
    getAllMatches(),
    getLatestPipelineSync(),
    getBacktestResults(),
  ]);
  const todayWibKey = getWibDateKey(new Date());
  const overallBt = backtests.find((b) => b.competition_code === "ALL");
  const highTierBt = backtests.find((b) => b.competition_code === "CONF" && b.season === "Tinggi");

  const upcomingMatches = matches.filter(
    (m) => m.status === "LIVE" || ((m.status === "SCHEDULED" || m.status === "LINEUP_READY") && getWibDateKey(m.kickoff_utc) >= todayWibKey)
  );
  const highConfUpcoming = upcomingMatches.filter((m) => m.prediction?.confidence === "Tinggi").length;

  return (
    <div className="space-y-5">
      {/* Content-First Sports Analytics Header (No generic AI gradient banner) */}
      <section className="rounded-xl border border-slate-800/90 bg-[#111724] p-4 sm:p-5">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-1">
            <h1 className="text-lg sm:text-xl font-extrabold tracking-tight text-white">
              Jadwal & Probabilitas Pertandingan Eropa <span className="text-sky-400">· WIB</span>
            </h1>
            <p className="text-xs text-slate-400 max-w-2xl leading-relaxed">
              Model statistik Dixon-Coles (Kandang/Tandang) + Rating Elo 10 Liga Eropa + Produktivitas Gol &amp; xG + Konteks Berita Sumber Whitelist (bukan status cedera terverifikasi).
            </p>
          </div>

          {/* Crisp KPI Strip */}
          <div className="grid grid-cols-3 gap-2 sm:flex sm:items-center sm:gap-2.5 shrink-0">
            <div className="rounded-lg border border-slate-800 bg-slate-900/80 px-3 py-2">
              <p className="text-[10px] uppercase tracking-wider text-slate-400">Mendatang</p>
              <p className="font-mono text-base sm:text-lg font-extrabold text-white tabular-nums">
                {upcomingMatches.length} <span className="text-[11px] font-normal text-slate-400">laga</span>
              </p>
            </div>

            <div className="rounded-lg border border-emerald-500/25 bg-emerald-500/10 px-3 py-2">
              <p className="text-[10px] uppercase tracking-wider text-emerald-300 flex items-center gap-1">
                <Flame className="h-3 w-3" /> Unggulan Kuat
              </p>
              <p className="font-mono text-base sm:text-lg font-extrabold text-emerald-300 tabular-nums">
                {highConfUpcoming}{" "}
                <span className="text-[11px] font-normal text-slate-300">
                  {highTierBt ? `(${highTierBt.accuracy_1x2.toFixed(0)}% baseline domestik)` : "laga"}
                </span>
              </p>
            </div>

            {overallBt && (
              <Link
                href="/track-record"
                className="rounded-lg border border-slate-800 bg-slate-900/80 px-3 py-2 hover:border-sky-500/40 transition-colors"
              >
                <p className="text-[10px] uppercase tracking-wider text-slate-400 flex items-center gap-1">
                  <BarChart3 className="h-3 w-3 text-sky-400" /> Baseline Historis
                </p>
                <p className="font-mono text-base sm:text-lg font-extrabold text-sky-300 tabular-nums">
                  {overallBt.accuracy_1x2.toFixed(1)}%{" "}
                  <span className="text-[10px] font-normal text-slate-400 hidden sm:inline">
                    ({overallBt.total_matches.toLocaleString("id-ID")} uji)
                  </span>
                </p>
              </Link>
            )}
          </div>
        </div>

        <div className="mt-3 pt-2.5 border-t border-slate-800/70 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
          <span>8 Kompetisi: UCL · UEL · UECL · EPL · Bundesliga · Ligue 1 · Serie A · La Liga</span>
          <div className="flex items-center gap-3">
            {latestSync && (
              <span className="inline-flex items-center gap-1 font-mono text-slate-400">
                <Clock className="h-3 w-3" />
                Sinkron: {formatWibTimestamp(latestSync)}
              </span>
            )}
            <Link
              href="/about"
              className="inline-flex items-center gap-1 font-semibold text-sky-400 hover:underline"
            >
              Metodologi <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
        </div>
      </section>

      <ScheduleClient matches={matches} todayWibKey={todayWibKey} />
    </div>
  );
}
