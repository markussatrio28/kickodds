import Link from "next/link";
import { BarChart3, CheckCircle2, Target, TrendingUp, XCircle } from "lucide-react";
import { CountryFlag } from "@/components/CountryFlag";
import { COMP_MAP } from "@/lib/competitions";
import { getBacktestResults, getEvaluatedMatches } from "@/lib/db";
import { formatWibShortDate } from "@/lib/time";

export const revalidate = 300;

export default async function TrackRecordPage() {
  const [backtests, evaluated] = await Promise.all([
    getBacktestResults(),
    getEvaluatedMatches(),
  ]);

  const overallBt = backtests.find((b) => b.competition_code === "ALL");
  const tierBts = ["Tinggi", "Sedang", "Rendah"]
    .map((t) => backtests.find((b) => b.competition_code === "CONF" && b.season === t))
    .filter((x): x is NonNullable<typeof x> => Boolean(x));
  const leagueBts = backtests.filter((b) => b.competition_code !== "ALL" && b.competition_code !== "CONF");

  // Live evaluated metrics
  const nEval = evaluated.length;
  const eval1x2 = nEval
    ? ((evaluated.filter((m) => m.evaluation?.correct_1x2).length / nEval) * 100).toFixed(1)
    : "-";
  const evalScore = nEval
    ? ((evaluated.filter((m) => m.evaluation?.correct_score).length / nEval) * 100).toFixed(1)
    : "-";
  const evalBrier = nEval
    ? (
        evaluated.reduce((s, m) => s + (m.evaluation?.brier ?? 0), 0) / nEval
      ).toFixed(4)
    : "-";

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-xl sm:text-2xl font-extrabold text-white">
          Rekam Jejak & Kalibrasi Model
        </h1>
        <p className="mt-1 text-xs sm:text-sm text-slate-400">
          Baseline historis model numerik dan evaluasi snapshot yang direkam sebelum kickoff.
          Backtest belum menguji seluruh fitur produksi, snapshot berita, cedera, atau lineup;
          hasil lama bukan bukti akurasi model revisi atau jaminan bebas kebocoran data.
        </p>
      </div>

      {/* 3-Season Walk-Forward Backtest Summary */}
      {overallBt && (
        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <BarChart3 className="h-4 w-4 text-sky-400" />
              Backtest Walk-Forward 3 Musim ({overallBt.season})
            </h2>
            <span className="font-mono text-xs text-slate-400">
              {overallBt.total_matches.toLocaleString("id-ID")} laga teruji
            </span>
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
            <div className="rounded-2xl border border-slate-800 bg-[#111827] p-4">
              <p className="text-xs text-slate-400">Akurasi 1X2</p>
              <p className="mt-1 font-mono text-2xl font-extrabold text-emerald-400">
                {overallBt.accuracy_1x2.toFixed(2)}%
              </p>
              <p className="mt-1 text-[11px] text-slate-400">Target PRD: ≥ 50%</p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-[#111827] p-4">
              <p className="text-xs text-slate-400">Akurasi Skor Tepat</p>
              <p className="mt-1 font-mono text-2xl font-extrabold text-sky-400">
                {overallBt.accuracy_score.toFixed(2)}%
              </p>
              <p className="mt-1 text-[11px] text-slate-400">Target PRD: ≥ 10%</p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-[#111827] p-4">
              <p className="text-xs text-slate-400">Brier Score (1X2)</p>
              <p className="mt-1 font-mono text-2xl font-extrabold text-white">
                {overallBt.brier_score.toFixed(4)}
              </p>
              <p className="mt-1 text-[11px] text-slate-400">Lebih kecil lebih baik (≤ 0,21)</p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-[#111827] p-4">
              <p className="text-xs text-slate-400">Log-Loss</p>
              <p className="mt-1 font-mono text-2xl font-extrabold text-slate-200">
                {overallBt.log_loss.toFixed(4)}
              </p>
              <p className="mt-1 text-[11px] text-slate-400">Acak seragam = 1,0986</p>
            </div>
          </div>

          {/* Accuracy by Confidence Tier */}
          {tierBts.length > 0 && (
            <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5">
              <h3 className="text-sm font-bold text-white mb-1">
                Akurasi per Tingkat Keyakinan
              </h3>
              <p className="text-xs text-slate-400 mb-3.5">
                Sepak bola punya banyak laga berimbang (35–50%). Pada laga berkeyakinan tinggi (peluang ≥ 60%), ketepatan model jauh lebih tinggi.
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {tierBts.map((t) => {
                  const accent =
                    t.season === "Tinggi"
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                      : t.season === "Sedang"
                      ? "border-sky-500/30 bg-sky-500/10 text-sky-300"
                      : "border-amber-500/25 bg-amber-500/5 text-amber-300";
                  const range =
                    t.season === "Tinggi" ? "Peluang ≥ 60%" : t.season === "Sedang" ? "Peluang 45–59%" : "Peluang < 45%";
                  return (
                    <div key={t.season} className={`rounded-xl border p-4 ${accent}`}>
                      <div className="flex items-center justify-between text-xs font-semibold">
                        <span>Keyakinan {t.season}</span>
                        <span className="font-mono text-[11px] opacity-80">{range}</span>
                      </div>
                      <p className="mt-2 font-mono text-2xl font-extrabold text-white">
                        {t.accuracy_1x2.toFixed(1)}%
                      </p>
                      <p className="mt-1 text-[11px] text-slate-300 font-mono">
                        {t.total_matches.toLocaleString("id-ID")} laga · Brier {t.brier_score.toFixed(3)} · Skor {t.accuracy_score.toFixed(1)}%
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Calibration Bar Chart */}
          {overallBt.calibration.length > 0 && (
            <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
                <div>
                  <h3 className="text-sm font-bold text-white flex items-center gap-2">
                    <Target className="h-4 w-4 text-sky-400" />
                    Kalibrasi Probabilitas (Prediksi vs Realisasi)
                  </h3>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Model terkalibrasi baik jika angka realisasi mendekati angka prediksi di tiap rentang.
                  </p>
                </div>
                <div className="flex items-center gap-3 text-[11px]">
                  <span className="inline-flex items-center gap-1.5 text-slate-300">
                    <span className="h-2.5 w-2.5 rounded-sm bg-sky-500" /> Prediksi Model
                  </span>
                  <span className="inline-flex items-center gap-1.5 text-slate-300">
                    <span className="h-2.5 w-2.5 rounded-sm bg-emerald-400" /> Realisasi Aktual
                  </span>
                </div>
              </div>

              <div className="space-y-3">
                {overallBt.calibration.map((b) => (
                  <div key={b.bucket} className="grid grid-cols-[74px_1fr_92px] items-center gap-3 text-xs">
                    <span className="font-mono text-slate-300">{b.bucket}</span>
                    <div className="space-y-1">
                      <div className="h-2 w-full rounded-full bg-slate-800 overflow-hidden">
                        <div
                          style={{ width: `${Math.min(100, b.predicted_pct)}%` }}
                          className="h-full bg-sky-500 rounded-full"
                        />
                      </div>
                      <div className="h-2 w-full rounded-full bg-slate-800 overflow-hidden">
                        <div
                          style={{ width: `${Math.min(100, b.actual_pct)}%` }}
                          className="h-full bg-emerald-400 rounded-full"
                        />
                      </div>
                    </div>
                    <div className="text-right font-mono text-[11px]">
                      <span className="text-sky-300">{b.predicted_pct}%</span>
                      <span className="text-slate-600"> / </span>
                      <span className="text-emerald-300 font-bold">{b.actual_pct}%</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Breakdown per league & season */}
          <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5">
            <h3 className="text-sm font-bold text-white mb-3">Rincian Backtest per Liga & Musim</h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="py-2 pr-3">Kompetisi</th>
                    <th className="py-2 px-2">Musim</th>
                    <th className="py-2 px-2 text-right">Laga</th>
                    <th className="py-2 px-2 text-right">Akurasi 1X2</th>
                    <th className="py-2 px-2 text-right">Skor Tepat</th>
                    <th className="py-2 px-2 text-right">Brier</th>
                    <th className="py-2 pl-2 text-right">Log-Loss</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-mono">
                  {leagueBts.map((r) => {
                    const comp = COMP_MAP[r.competition_code];
                    return (
                      <tr key={`${r.competition_code}-${r.season}`} className="text-slate-300">
                        <td className="py-2 pr-3 font-sans">
                          <span className="inline-flex items-center gap-2 font-medium text-slate-100">
                            {comp && <CountryFlag code={comp.flag_code} />}
                            {comp?.name ?? r.competition_code}
                          </span>
                        </td>
                        <td className="py-2 px-2 text-slate-400">{r.season}</td>
                        <td className="py-2 px-2 text-right">{r.total_matches}</td>
                        <td className="py-2 px-2 text-right text-emerald-300 font-bold">
                          {r.accuracy_1x2.toFixed(1)}%
                        </td>
                        <td className="py-2 px-2 text-right text-sky-300">
                          {r.accuracy_score.toFixed(1)}%
                        </td>
                        <td className="py-2 px-2 text-right">{r.brier_score.toFixed(4)}</td>
                        <td className="py-2 pl-2 text-right text-slate-400">{r.log_loss.toFixed(4)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}

      {/* Live Evaluated Matches */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-bold text-white flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-emerald-400" />
            Evaluasi Laga Terbaru ({nEval} laga selesai)
          </h2>
          {nEval > 0 && (
            <div className="flex items-center gap-3 text-xs font-mono text-slate-300">
              <span>1X2: <strong className="text-emerald-400">{eval1x2}%</strong></span>
              <span>Skor: <strong className="text-sky-400">{evalScore}%</strong></span>
              <span>Brier: <strong className="text-white">{evalBrier}</strong></span>
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5">
          {evaluated.length === 0 ? (
            <p className="text-xs text-slate-400 text-center py-6">
              Belum ada laga selesai yang dievaluasi. Evaluasi berjalan otomatis setelah pertandingan berakhir.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="py-2 pr-3">Tanggal</th>
                    <th className="py-2 pr-3">Kompetisi</th>
                    <th className="py-2 pr-3">Pertandingan</th>
                    <th className="py-2 px-2 text-center">Prediksi</th>
                    <th className="py-2 px-2 text-center">Hasil</th>
                    <th className="py-2 pl-2 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {evaluated.map((m) => (
                    <tr key={m.id} className="hover:bg-slate-800/30">
                      <td className="py-2.5 pr-3 font-mono text-slate-400 whitespace-nowrap">
                        {formatWibShortDate(m.kickoff_utc)}
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap">
                        <span className="inline-flex items-center gap-1.5 text-slate-300">
                          <CountryFlag code={m.flag_code} />
                          {m.competition_code}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3">
                        <Link
                          href={`/match/${encodeURIComponent(m.id)}`}
                          className="font-medium text-slate-100 hover:text-sky-300"
                        >
                          {m.home.short_name} vs {m.away.short_name}
                        </Link>
                      </td>
                      <td className="py-2.5 px-2 text-center font-mono text-sky-300">
                        {m.evaluation?.predicted_score}
                        {m.prediction && (
                          <span className="block text-[10px] text-slate-400">
                            {m.prediction.p_home}/{m.prediction.p_draw}/{m.prediction.p_away}
                          </span>
                        )}
                      </td>
                      <td className="py-2.5 px-2 text-center font-mono font-bold text-white">
                        {m.evaluation?.actual_score}
                      </td>
                      <td className="py-2.5 pl-2 text-right whitespace-nowrap">
                        {m.evaluation?.correct_1x2 ? (
                          <span className="inline-flex items-center gap-1 font-semibold text-emerald-400">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            {m.evaluation.correct_score ? "Tepat Skor" : "Tepat"}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 font-semibold text-rose-400">
                            <XCircle className="h-3.5 w-3.5" />
                            Meleset
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
