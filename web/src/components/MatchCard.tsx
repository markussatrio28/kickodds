import Link from "next/link";
import { CheckCircle2, Clock, MapPin, Moon, XCircle } from "lucide-react";
import type { MatchListItem } from "@/lib/types";
import { formatWibTime, isDiniHariWib } from "@/lib/time";
import { CountryFlag } from "./CountryFlag";
import { ProbBar } from "./ProbBar";
import { TeamBadge } from "./TeamBadge";

const STATUS_BADGE: Record<MatchListItem["status"], { label: string; cls: string }> = {
  SCHEDULED: { label: "Terjadwal", cls: "bg-slate-800 text-slate-300 border-slate-700" },
  LINEUP_READY: { label: "Lineup Rilis", cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30" },
  LIVE: { label: "Berlangsung", cls: "bg-rose-500/20 text-rose-300 border-rose-500/40 animate-pulse" },
  FINISHED: { label: "Selesai", cls: "bg-slate-800/80 text-slate-400 border-slate-700/80" },
  POSTPONED: { label: "Ditunda", cls: "bg-amber-500/15 text-amber-300 border-amber-500/30" },
};

const VERSION_LABEL: Record<string, string> = {
  H2: "H-2",
  H1: "H-1",
  LINEUP: "Lineup Resmi",
};

export function MatchCard({ match }: { match: MatchListItem }) {
  const diniHari = isDiniHariWib(match.kickoff_utc);
  const wibTime = formatWibTime(match.kickoff_utc);
  const st = STATUS_BADGE[match.status] ?? STATUS_BADGE.SCHEDULED;
  const pred = match.prediction;
  const topScore = pred?.top_scores?.[0]?.score;

  return (
    <Link
      href={`/match/${encodeURIComponent(match.id)}`}
      className="group block rounded-2xl border border-slate-800/90 bg-[#111827] p-4 transition-all hover:border-sky-500/40 hover:bg-[#141D2F] hover:shadow-lg hover:shadow-sky-950/20"
    >
      {/* Top metadata row */}
      <div className="flex items-center justify-between gap-2 text-xs mb-3">
        <div className="flex items-center gap-2 min-w-0">
          <CountryFlag code={match.flag_code} />
          <span className="font-semibold text-slate-200 truncate">{match.competition_code}</span>
          {match.matchday && (
            <span className="text-slate-500 hidden sm:inline">· Matchday {match.matchday}</span>
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {diniHari && match.status !== "FINISHED" && (
            <span
              className="inline-flex items-center gap-1 rounded-full border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 text-[10px] font-semibold text-indigo-300"
              title="Laga Eropa dini hari WIB (00:00–05:59)"
            >
              <Moon className="h-2.5 w-2.5" />
              Dini hari
            </span>
          )}
          <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${st.cls}`}>
            {st.label}
          </span>
        </div>
      </div>

      {/* Teams + Score / Kickoff WIB */}
      <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 mb-3.5">
        <div className="flex items-center gap-2.5 min-w-0">
          <TeamBadge
            abbreviation={match.home.abbreviation}
            colorPrimary={match.home.color_primary}
            colorSecondary={match.home.color_secondary}
            name={match.home.name}
          />
          <div className="min-w-0">
            <p className="font-semibold text-sm text-white truncate group-hover:text-sky-300 transition-colors">
              {match.home.short_name}
            </p>
            <p className="text-[11px] text-slate-500">Kandang</p>
          </div>
        </div>

        <div className="flex flex-col items-center justify-center px-2 text-center">
          {match.status === "FINISHED" || match.status === "LIVE" ? (
            <div className="font-mono tabular-nums text-xl font-extrabold text-white tracking-wider">
              {match.home_score ?? 0} - {match.away_score ?? 0}
            </div>
          ) : (
            <div className="inline-flex items-center gap-1 rounded-lg bg-slate-900/90 border border-slate-800 px-2.5 py-1 font-mono tabular-nums text-xs font-bold text-sky-300">
              <Clock className="h-3 w-3 text-sky-400" />
              {wibTime}
            </div>
          )}
          {topScore && (
            <span className="mt-1 text-[11px] text-slate-400 font-mono tabular-nums">
              Pred: <strong className="text-slate-200">{topScore}</strong>
            </span>
          )}
        </div>

        <div className="flex items-center justify-end gap-2.5 min-w-0 text-right">
          <div className="min-w-0">
            <p className="font-semibold text-sm text-white truncate group-hover:text-sky-300 transition-colors">
              {match.away.short_name}
            </p>
            <p className="text-[11px] text-slate-500">Tandang</p>
          </div>
          <TeamBadge
            abbreviation={match.away.abbreviation}
            colorPrimary={match.away.color_primary}
            colorSecondary={match.away.color_secondary}
            name={match.away.name}
          />
        </div>
      </div>

      {/* Probability Bar */}
      {pred ? (
        <div className="pt-2.5 border-t border-slate-800/80">
          <ProbBar
            pHome={pred.p_home}
            pDraw={pred.p_draw}
            pAway={pred.p_away}
            homeLabel={match.home.abbreviation}
            awayLabel={match.away.abbreviation}
            compact
          />
          <div className="mt-2.5 flex items-center justify-between gap-2 text-[11px] text-slate-400">
            <span className="inline-flex items-center gap-1 truncate">
              {match.venue ? (
                <>
                  <MapPin className="h-3 w-3 shrink-0 text-slate-500" />
                  <span className="truncate">{match.venue}</span>
                </>
              ) : (
                <span>Keyakinan: {pred.confidence}</span>
              )}
            </span>

            <div className="flex items-center gap-2 shrink-0">
              {match.evaluation && (
                <span
                  className={`inline-flex items-center gap-1 font-semibold ${
                    match.evaluation.correct_1x2 ? "text-emerald-400" : "text-rose-400"
                  }`}
                >
                  {match.evaluation.correct_1x2 ? (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      {match.evaluation.correct_score ? "Tepat Skor!" : "Tepat 1X2"}
                    </>
                  ) : (
                    <>
                      <XCircle className="h-3.5 w-3.5" />
                      Meleset
                    </>
                  )}
                </span>
              )}
              {!match.evaluation && (
                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-300">
                  {VERSION_LABEL[pred.version] ?? pred.version}
                </span>
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="pt-2 border-t border-slate-800/80 text-xs text-slate-500 text-center">
          Prediksi sedang disiapkan…
        </div>
      )}
    </Link>
  );
}
