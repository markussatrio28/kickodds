"use client";

import React, { useId, useState } from "react";
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  ExternalLink,
  History,
  Info,
  Minus,
  Newspaper,
  Sparkles,
  TrendingUp,
  Users,
} from "lucide-react";
import { formatWibShortDate, formatWibTimestamp } from "@/lib/time";
import type { AvailabilityEntry, FormEntry, MatchDetail } from "@/lib/types";
import { PitchView } from "./PitchView";
import { ProbBar } from "./ProbBar";
import { TeamBadge } from "./TeamBadge";
import { TeamComparisonBars } from "./TeamComparisonBars";

type TabId = "prediksi" | "form" | "skuad" | "berita" | "info";

const TABS: { id: TabId; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: "prediksi", label: "Prediksi", icon: Sparkles },
  { id: "form", label: "Form & H2H", icon: TrendingUp },
  { id: "skuad", label: "Skuad", icon: Users },
  { id: "berita", label: "Isu & Berita", icon: Newspaper },
  { id: "info", label: "Info", icon: Info },
];

const IMPACT_CLS: Record<string, string> = {
  besar: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  sedang: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  kecil: "bg-slate-800 text-slate-300 border-slate-700",
};

const CONF_CLS: Record<string, string> = {
  Tinggi: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  Sedang: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  Rendah: "bg-amber-500/15 text-amber-300 border-amber-500/30",
};

function FormCard({ teamName, entries }: { teamName: string; entries: FormEntry[] }) {
  const avgGf = entries.length ? (entries.reduce((s, e) => s + e.gf, 0) / entries.length).toFixed(1) : "-";
  const avgGa = entries.length ? (entries.reduce((s, e) => s + e.ga, 0) / entries.length).toFixed(1) : "-";
  const cs = entries.filter((e) => e.ga === 0).length;

  return (
    <div className="rounded-2xl border border-slate-800 bg-[#111827] p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-bold text-white">{teamName} — 5 Laga Terakhir</h3>
        <div className="flex items-center gap-1">
          {entries.map((e, i) => (
            <span
              key={i}
              className={`flex h-6 w-6 items-center justify-center rounded-md font-mono text-xs font-bold ${
                e.result === "W"
                  ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
                  : e.result === "D"
                  ? "bg-slate-700/60 text-slate-300 border border-slate-600/50"
                  : "bg-rose-500/20 text-rose-300 border border-rose-500/30"
              }`}
            >
              {e.result === "W" ? "M" : e.result === "D" ? "S" : "K"}
            </span>
          ))}
        </div>
      </div>

      {entries.length === 0 ? (
        <p className="text-xs text-slate-400 py-4 text-center">Data 5 laga terakhir belum tersedia.</p>
      ) : (
        <>
          <div className="divide-y divide-slate-800/70">
            {entries.map((e) => (
              <div key={e.match_ref} className="flex items-center justify-between py-2.5 text-xs gap-2">
                <div className="min-w-0">
                  <p className="font-medium text-slate-200 truncate">
                    <span className="text-slate-400 mr-1.5 font-mono">{e.is_home ? "KDG" : "TDG"}</span>
                    vs {e.opponent_name}
                  </p>
                  <p className="text-[11px] text-slate-400">
                    {formatWibShortDate(e.match_date)}
                    {e.competition_name ? ` · ${e.competition_name}` : ""}
                  </p>
                </div>
                <div className="text-right shrink-0">
                  <span className="font-mono tabular-nums font-bold text-slate-100 block">
                    {e.gf} - {e.ga}
                  </span>
                  {e.xg_for != null && e.xg_against != null && (
                    <span className="font-mono text-[10px] text-sky-400/80">
                      xG {e.xg_for.toFixed(1)}–{e.xg_against.toFixed(1)}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>

          <div className="mt-3 pt-3 border-t border-slate-800 grid grid-cols-3 gap-2 text-center">
            <div className="rounded-lg bg-slate-900/70 p-2">
              <p className="text-[10px] text-slate-400">Rata-rata Gol</p>
              <p className="font-mono text-sm font-bold text-sky-300">{avgGf}</p>
            </div>
            <div className="rounded-lg bg-slate-900/70 p-2">
              <p className="text-[10px] text-slate-400">Kebobolan/Laga</p>
              <p className="font-mono text-sm font-bold text-orange-300">{avgGa}</p>
            </div>
            <div className="rounded-lg bg-slate-900/70 p-2">
              <p className="text-[10px] text-slate-400">Clean Sheet</p>
              <p className="font-mono text-sm font-bold text-emerald-300">{cs}/{entries.length}</p>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function AvailabilityList({ teamName, items }: { teamName: string; items: AvailabilityEntry[] }) {
  const TYPE_ID: Record<string, { label: string; cls: string }> = {
    injury: { label: "Cedera", cls: "bg-rose-500/15 text-rose-300 border-rose-500/30" },
    suspension: { label: "Skorsing", cls: "bg-orange-500/15 text-orange-300 border-orange-500/30" },
    doubtful: { label: "Diragukan", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" },
  };
  return (
    <div className="rounded-2xl border border-slate-800 bg-[#111827] p-4">
      <h4 className="text-sm font-bold text-white mb-3 flex items-center gap-2">
        <AlertTriangle className="h-4 w-4 text-amber-400" />
        Cedera & Skorsing — {teamName}
      </h4>
      {items.length === 0 ? (
        <p className="text-xs text-slate-400">
          Tidak ada laporan cedera/skorsing mayor yang tercatat dari sumber resmi saat ini.
        </p>
      ) : (
        <ul className="space-y-2.5">
          {items.map((a, idx) => {
            const t = TYPE_ID[a.type] ?? TYPE_ID.injury;
            return (
              <li key={idx} className="rounded-xl border border-slate-800/80 bg-slate-900/60 p-3 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-white">{a.player_name}</span>
                  <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${t.cls}`}>
                    {t.label}
                  </span>
                </div>
                {a.detail && <p className="mt-1 text-slate-400 leading-relaxed">{a.detail}</p>}
                <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-400">
                  <span>Sumber: {a.source}</span>
                  {a.source_url && (
                    <a
                      href={a.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-sky-400 hover:underline"
                    >
                      Buka sumber <ExternalLink className="h-2.5 w-2.5" />
                    </a>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function MatchDetailTabs({ match }: { match: MatchDetail }) {
  const [activeTab, setActiveTab] = useState<TabId>("prediksi");
  const pred = match.prediction;
  const tabsId = useId();

  return (
    <div className="space-y-5">
      {/* Tab bar */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1 border-b border-slate-800" role="tablist" aria-label="Detail pertandingan">
        {TABS.map((t) => {
          const Icon = t.icon;
          const active = activeTab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`${tabsId}-${t.id}`}
              aria-selected={active}
              tabIndex={active ? 0 : -1}
              onKeyDown={(event) => {
                const index = TABS.findIndex((tab) => tab.id === t.id);
                const next = event.key === "ArrowRight" ? (index + 1) % TABS.length
                  : event.key === "ArrowLeft" ? (index + TABS.length - 1) % TABS.length
                  : event.key === "Home" ? 0 : event.key === "End" ? TABS.length - 1 : -1;
                if (next < 0) return;
                event.preventDefault();
                setActiveTab(TABS[next].id);
                event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
              }}
              onClick={() => setActiveTab(t.id)}
              className={`shrink-0 inline-flex items-center gap-1.5 rounded-t-xl px-4 py-2.5 text-xs sm:text-sm font-semibold transition-colors border-b-2 ${
                active
                  ? "border-sky-400 text-sky-300 bg-sky-500/10"
                  : "border-transparent text-slate-400 hover:text-slate-200 hover:bg-slate-800/40"
              }`}
            >
              <Icon className="h-4 w-4" />
              {t.label}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" aria-labelledby={`${tabsId}-${activeTab}`} tabIndex={0}>
      {/* TAB 1: PREDIKSI */}
      {activeTab === "prediksi" && (
        <div className="space-y-5">
          {!pred ? (
            <div className="rounded-2xl border border-slate-800 bg-[#111827] p-8 text-center text-sm text-slate-400">
              Prediksi untuk pertandingan ini sedang diproses oleh model.
            </div>
          ) : (
            <>
              {/* Probabilities & Top Scores */}
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <div className="lg:col-span-2 rounded-2xl border border-slate-800 bg-[#111827] p-5 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-base font-bold text-white">Peluang Menang / Seri / Kalah</h2>
                    <div className="flex items-center gap-2">
                      <span className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${CONF_CLS[pred.confidence]}`}>
                        Keyakinan {pred.confidence}
                      </span>
                      <span className="rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-[11px] font-medium text-slate-300">
                        Versi {pred.version === "LINEUP" ? "Lineup Resmi" : pred.version === "H1" ? "H-1" : "H-2"}
                      </span>
                    </div>
                  </div>

                  <ProbBar
                    pHome={pred.p_home}
                    pDraw={pred.p_draw}
                    pAway={pred.p_away}
                    homeLabel={match.home.short_name}
                    awayLabel={match.away.short_name}
                  />

                  {/* Expected goals */}
                  <div className="grid grid-cols-2 gap-3 pt-2">
                    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 flex items-center justify-between">
                      <span className="text-xs text-slate-400">Proyeksi Gol {match.home.abbreviation}</span>
                      <span className="font-mono text-base font-bold text-blue-400">
                        {pred.lambda_home.toFixed(2)}
                      </span>
                    </div>
                    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 flex items-center justify-between">
                      <span className="text-xs text-slate-400">Proyeksi Gol {match.away.abbreviation}</span>
                      <span className="font-mono text-base font-bold text-orange-400">
                        {pred.lambda_away.toFixed(2)}
                      </span>
                    </div>
                  </div>

                  {/* Conclusion Box */}
                  <div className="rounded-xl border border-sky-500/25 bg-sky-500/5 p-4">
                    <p className="text-xs font-bold uppercase tracking-wider text-sky-400 mb-1.5">
                      Kesimpulan Analisis
                    </p>
                    <p className="text-sm leading-relaxed text-slate-200">{pred.conclusion}</p>
                    <p className="mt-2 text-[11px] text-slate-400">
                      Diperbarui: {formatWibTimestamp(pred.created_at)} · Mesin:{" "}
                      {pred.model_source === "dixon-coles+gemini"
                        ? "Dixon-Coles + Elo + Riset Gemini AI"
                        : "Dixon-Coles + Elo + Riset Berita Terverifikasi"}
                    </p>
                  </div>
                </div>

                {/* Predicted Score Card */}
                <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5 flex flex-col justify-between">
                  <div>
                    <h3 className="text-sm font-bold text-white mb-3">Prediksi Skor</h3>
                    {pred.top_scores[0] && (
                      <div className="rounded-xl border border-sky-500/30 bg-gradient-to-br from-sky-500/15 to-slate-900 p-4 text-center mb-3">
                        <span className="text-[11px] font-semibold uppercase tracking-wider text-sky-300">
                          Skor Paling Mungkin
                        </span>
                        <p className="mt-1 font-mono tabular-nums text-4xl font-extrabold text-white tracking-widest">
                          {pred.top_scores[0].score}
                        </p>
                        <p className="mt-1 text-xs text-slate-400">
                          Probabilitas matriks: <strong className="text-sky-300">{pred.top_scores[0].prob}%</strong>
                        </p>
                      </div>
                    )}

                    {pred.top_scores.length > 1 && (
                      <div className="space-y-1.5">
                        <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                          Distribusi Skor Lainnya
                        </p>
                        <div className="grid grid-cols-2 gap-1.5">
                          {pred.top_scores.slice(1, 5).map((alt) => (
                            <div
                              key={alt.score}
                              className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2"
                            >
                              <span className="font-mono text-sm font-bold text-slate-100">{alt.score}</span>
                              <span className="font-mono text-xs text-slate-400">{alt.prob}%</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Knockout tie qualification probability (PRD F-12) */}
                  {pred.ko_prob_home != null && pred.ko_prob_away != null && (
                    <div className="mt-4 pt-3 border-t border-slate-800">
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-indigo-300 mb-2">
                        Peluang Lolos Babak Berikutnya (Leg 2)
                      </p>
                      <div className="flex items-center justify-between text-xs font-mono mb-1">
                        <span className="text-blue-400 font-bold">
                          {match.home.abbreviation} {pred.ko_prob_home}%
                        </span>
                        <span className="text-orange-400 font-bold">
                          {pred.ko_prob_away}% {match.away.abbreviation}
                        </span>
                      </div>
                      <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-800 gap-[2px]">
                        <div style={{ width: `${pred.ko_prob_home}%` }} className="bg-blue-500" />
                        <div style={{ width: `${pred.ko_prob_away}%` }} className="bg-orange-500" />
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {/* Visual Head-to-Head Strength Comparison Bars */}
              <TeamComparisonBars match={match} />

              {/* Key Factors */}
              <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5">
                <h3 className="text-sm font-bold text-white mb-3.5">
                  Faktor Kunci Pembentuk Prediksi ({pred.factors?.length ?? 0})
                </h3>
                <div className="space-y-2.5">
                  {(pred.factors ?? []).map((f) => {
                    const teamLabel =
                      f.team === "home"
                        ? match.home.short_name
                        : f.team === "away"
                        ? match.away.short_name
                        : "Kedua Tim";
                    return (
                      <div
                        key={f.id}
                        className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-xl border border-slate-800/80 bg-slate-900/60 p-3.5"
                      >
                        <div className="flex items-start gap-3 min-w-0">
                          <span
                            className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${
                              f.direction === "up"
                                ? "bg-emerald-500/15 text-emerald-400"
                                : f.direction === "down"
                                ? "bg-rose-500/15 text-rose-400"
                                : "bg-slate-800 text-slate-400"
                            }`}
                            role="img"
                            aria-label={f.direction === "up" ? "Menaikkan peluang" : f.direction === "down" ? "Menurunkan peluang" : "Netral"}
                          >
                            {f.direction === "up" ? (
                              <ArrowUpRight className="h-4 w-4" />
                            ) : f.direction === "down" ? (
                              <ArrowDownRight className="h-4 w-4" />
                            ) : (
                              <Minus className="h-4 w-4" />
                            )}
                          </span>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5 mb-0.5">
                              <span className="text-xs font-bold text-white">{teamLabel}</span>
                              <span className={`rounded border px-1.5 py-0.2 text-[10px] font-semibold capitalize ${IMPACT_CLS[f.impact]}`}>
                                Dampak {f.impact}
                              </span>
                            </div>
                            <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">{f.summary}</p>
                          </div>
                        </div>

                        <div className="sm:text-right shrink-0 pl-10 sm:pl-0">
                          {f.source_url ? (
                            <a
                              href={f.source_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:underline"
                            >
                              {f.source_name}
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          ) : (
                            <span className="text-xs text-slate-400">{f.source_name}</span>
                          )}
                          {f.source_date && (
                            <p className="text-[10px] text-slate-400 font-mono">{f.source_date}</p>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Prediction Version History */}
              {match.prediction_history.length > 1 && (
                <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5">
                  <h3 className="text-sm font-bold text-white mb-3 flex items-center gap-2">
                    <History className="h-4 w-4 text-slate-400" />
                    Riwayat Pembaruan Prediksi
                  </h3>
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs text-left">
                      <thead className="text-slate-400 border-b border-slate-800">
                        <tr>
                          <th className="py-2 pr-3">Versi</th>
                          <th className="py-2 pr-3">Waktu (WIB)</th>
                          <th className="py-2 pr-3">1X2</th>
                          <th className="py-2">Skor</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70 font-mono">
                        {match.prediction_history.map((ph) => (
                          <tr key={ph.id} className="text-slate-300">
                            <td className="py-2 pr-3 font-sans font-semibold">{ph.version}</td>
                            <td className="py-2 pr-3">{formatWibTimestamp(ph.created_at)}</td>
                            <td className="py-2 pr-3">
                              {ph.p_home}% / {ph.p_draw}% / {ph.p_away}%
                            </td>
                            <td className="py-2">{ph.top_scores[0]?.score ?? "-"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* TAB 2: FORM & H2H */}
      {activeTab === "form" && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <FormCard teamName={match.home.short_name} entries={match.home_form} />
            <FormCard teamName={match.away.short_name} entries={match.away_form} />
          </div>

          <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5">
            <h3 className="text-sm font-bold text-white mb-3">
              Head-to-Head ({match.h2h.length} Pertemuan Terakhir)
            </h3>
            {match.h2h.length === 0 ? (
              <p className="text-xs text-slate-400">
                Belum ada catatan pertemuan langsung dalam 3 musim terakhir.
              </p>
            ) : (
              <div className="divide-y divide-slate-800/70">
                {match.h2h.map((h, i) => (
                  <div key={i} className="flex items-center justify-between py-2.5 text-xs gap-2">
                    <span className="text-slate-400 font-mono shrink-0">
                      {formatWibShortDate(h.past_date)}
                    </span>
                    <div className="flex items-center gap-2 flex-1 justify-center text-slate-200 min-w-0">
                      <span className="truncate text-right flex-1">{h.home_team}</span>
                      <span className="rounded bg-slate-800 px-2 py-0.5 font-mono font-bold text-white shrink-0">
                        {h.home_score} - {h.away_score}
                      </span>
                      <span className="truncate text-left flex-1">{h.away_team}</span>
                    </div>
                    <span className="text-[10px] text-slate-400 hidden sm:inline shrink-0">
                      {h.competition_name}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: SKUAD */}
      {activeTab === "skuad" && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <AvailabilityList teamName={match.home.short_name} items={match.home_availability} />
            <AvailabilityList teamName={match.away.short_name} items={match.away_availability} />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <PitchView
              teamName={match.home.name}
              colorPrimary={match.home.color_primary}
              lineup={match.home_lineup}
            />
            <PitchView
              teamName={match.away.name}
              colorPrimary={match.away.color_primary}
              lineup={match.away_lineup}
            />
          </div>
        </div>
      )}

      {/* TAB 4: ISU & BERITA */}
      {activeTab === "berita" && (
        <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-sm font-bold text-white">
              Isu & Berita Relevan (Sumber Terverifikasi)
            </h3>
            <span className="text-[11px] text-slate-400">Whitelist media olahraga resmi</span>
          </div>
          {match.news.length === 0 ? (
            <p className="text-xs text-slate-400">
              Belum ada berita terbaru yang menyinggung kedua tim dalam 7 hari terakhir.
            </p>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
              {match.news.map((n) => (
                <a
                  key={n.id}
                  href={n.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="group flex flex-col justify-between rounded-xl border border-slate-800/80 bg-slate-900/60 p-4 hover:border-sky-500/40 transition-colors"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2 text-[11px] mb-1.5">
                      <span className="font-semibold text-sky-400">{n.source_name}</span>
                      <span className="text-slate-400 font-mono">
                        {formatWibShortDate(n.published_at)}
                      </span>
                    </div>
                    <h4 className="text-sm font-semibold text-slate-100 group-hover:text-sky-300 transition-colors line-clamp-2">
                      {n.title}
                    </h4>
                    {n.summary && (
                      <p className="mt-1.5 text-xs text-slate-400 line-clamp-3 leading-relaxed">
                        {n.summary}
                      </p>
                    )}
                  </div>
                  <span className="mt-3 inline-flex items-center gap-1 text-[11px] font-medium text-sky-400">
                    Baca di {n.source_name} <ExternalLink className="h-3 w-3" />
                  </span>
                </a>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 5: INFO & KLASEMEN RINGKAS */}
      {activeTab === "info" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="rounded-2xl border border-slate-800 bg-[#111827] p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white mb-2">Informasi Pertandingan</h3>
            <div className="flex justify-between py-2 border-b border-slate-800/70">
              <span className="text-slate-400">Kompetisi</span>
              <span className="font-medium text-slate-200">{match.competition_name}</span>
            </div>
            <div className="flex justify-between py-2 border-b border-slate-800/70">
              <span className="text-slate-400">Babak / Matchday</span>
              <span className="font-medium text-slate-200">
                {match.matchday ? `Matchday ${match.matchday}` : match.stage || "-"}
              </span>
            </div>
            <div className="flex justify-between py-2 border-b border-slate-800/70">
              <span className="text-slate-400">Stadion</span>
              <span className="font-medium text-slate-200 text-right">
                {match.venue || "-"}
                {match.city ? `, ${match.city}` : ""}
              </span>
            </div>
            <div className="flex justify-between py-2 border-b border-slate-800/70">
              <span className="text-slate-400">Wasit</span>
              <span className="font-medium text-slate-200">{match.referee || "Belum diumumkan"}</span>
            </div>
            <div className="flex justify-between py-2">
              <span className="text-slate-400">Rating Elo</span>
              <span className="font-mono text-slate-200">
                {match.home.abbreviation} {Math.round(match.home.elo_rating)} · {match.away.abbreviation}{" "}
                {Math.round(match.away.elo_rating)}
              </span>
            </div>
          </div>

          <div className="lg:col-span-2 rounded-2xl border border-slate-800 bg-[#111827] p-5">
            <h3 className="text-sm font-bold text-white mb-3">
              Posisi di Klasemen {match.competition_name}
            </h3>
            {match.standings_context.length === 0 ? (
              <p className="text-xs text-slate-400">Data klasemen belum tersedia.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="text-slate-400 border-b border-slate-800 text-left">
                    <tr>
                      <th className="py-2 pr-2">#</th>
                      <th className="py-2 pr-3">Tim</th>
                      <th className="py-2 px-2 text-center">M</th>
                      <th className="py-2 px-2 text-center">Mn</th>
                      <th className="py-2 px-2 text-center">S</th>
                      <th className="py-2 px-2 text-center">K</th>
                      <th className="py-2 px-2 text-center">SG</th>
                      <th className="py-2 pl-2 text-right">Poin</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {match.standings_context
                      .filter(
                        (s) =>
                          s.team_id === match.home.id ||
                          s.team_id === match.away.id ||
                          s.rank <= 4
                      )
                      .map((s) => {
                        const isMatchTeam = s.team_id === match.home.id || s.team_id === match.away.id;
                        return (
                          <tr
                            key={s.team_id}
                            className={isMatchTeam ? "bg-sky-500/10 text-white font-semibold" : "text-slate-400"}
                          >
                            <td className="py-2 pr-2 font-mono">{s.rank}</td>
                            <td className="py-2 pr-3 flex items-center gap-2">
                              <TeamBadge
                                abbreviation={s.team_abbr}
                                colorPrimary={s.color_primary}
                                colorSecondary={s.color_secondary}
                                size="sm"
                              />
                              <span className="truncate">{s.team_short}</span>
                            </td>
                            <td className="py-2 px-2 text-center font-mono">{s.played}</td>
                            <td className="py-2 px-2 text-center font-mono">{s.won}</td>
                            <td className="py-2 px-2 text-center font-mono">{s.drawn}</td>
                            <td className="py-2 px-2 text-center font-mono">{s.lost}</td>
                            <td className="py-2 px-2 text-center font-mono">
                              {s.gd > 0 ? `+${s.gd}` : s.gd}
                            </td>
                            <td className="py-2 pl-2 text-right font-mono font-bold text-slate-100">
                              {s.points}
                            </td>
                          </tr>
                        );
                      })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
      </div>
    </div>
  );
}
