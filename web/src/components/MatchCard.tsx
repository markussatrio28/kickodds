"use client";

import React from "react";
import Link from "next/link";
import { CheckCircle2, Flame, Moon, Star, XCircle } from "lucide-react";
import type { MatchListItem } from "@/lib/types";
import { formatWibTime, isDiniHariWib } from "@/lib/time";
import { CountryFlag } from "./CountryFlag";
import { ProbBar } from "./ProbBar";
import { TeamBadge } from "./TeamBadge";

const STATUS_BADGE: Record<MatchListItem["status"], { label: string; cls: string }> = {
  SCHEDULED: { label: "Terjadwal", cls: "text-slate-400" },
  LINEUP_READY: { label: "Lineup Resmi", cls: "text-emerald-400 font-semibold" },
  LIVE: { label: "LIVE", cls: "text-rose-400 font-bold animate-pulse" },
  FINISHED: { label: "Selesai", cls: "text-slate-400" },
  POSTPONED: { label: "Ditunda", cls: "text-amber-400" },
};

interface MatchCardProps {
  match: MatchListItem;
  showLeagueHeader?: boolean;
  favTeams?: string[];
  onToggleFavTeam?: (teamId: string, e: React.MouseEvent) => void;
}

export function MatchCard({
  match,
  showLeagueHeader = true,
  favTeams = [],
  onToggleFavTeam,
}: MatchCardProps) {
  const diniHari = isDiniHariWib(match.kickoff_utc);
  const wibTime = formatWibTime(match.kickoff_utc);
  const st = STATUS_BADGE[match.status] ?? STATUS_BADGE.SCHEDULED;
  const pred = match.prediction;
  const topScore = pred?.top_scores?.[0]?.score;
  const isFinishedOrLive = match.status === "FINISHED" || match.status === "LIVE";

  const homeFav = favTeams.includes(match.home.id);
  const awayFav = favTeams.includes(match.away.id);

  // Determine favored team label
  let favText = "";
  let favColor = "text-slate-300 border-slate-700 bg-slate-800/80";
  if (pred) {
    if (pred.p_draw >= pred.p_home && pred.p_draw >= pred.p_away) {
      favText = `Ketat / Seri ${pred.p_draw}%`;
    } else if (Math.abs(pred.p_home - pred.p_away) <= 3 && pred.p_draw >= 29) {
      favText = `Seimbang · ${pred.p_draw}% Seri`;
    } else if (pred.p_home > pred.p_away) {
      favText = `${match.home.abbreviation} ${pred.p_home}%`;
      favColor = "text-blue-300 border-blue-500/30 bg-blue-500/10";
    } else {
      favText = `${match.away.abbreviation} ${pred.p_away}%`;
      favColor = "text-orange-300 border-orange-500/30 bg-orange-500/10";
    }
  }

  return (
    <div
      className="group relative flex flex-col justify-between rounded-xl border border-slate-800/90 bg-[#111724] p-3.5 sm:p-4 transition-colors hover:border-slate-600 hover:bg-[#151D2E] focus-visible:outline-2 focus-visible:outline-sky-400"
    >
      {/* Top Row: Time WIB + League (optional) + Confidence / Status */}
      <div className="flex items-center justify-between gap-2 text-[11px] mb-3">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-mono tabular-nums font-bold text-slate-200 bg-slate-900 border border-slate-800 rounded px-1.5 py-0.5">
            {wibTime}
          </span>
          {diniHari && match.status !== "FINISHED" && (
            <span
              className="inline-flex items-center gap-1 text-[10px] font-medium text-indigo-300"
              title="Dini hari WIB (00:00–05:59)"
            >
              <Moon className="h-3 w-3" />
              <span className="hidden sm:inline">Dini hari</span>
            </span>
          )}
          {showLeagueHeader && (
            <span className="inline-flex items-center gap-1.5 text-slate-400 truncate">
              <CountryFlag code={match.flag_code} className="w-4 h-2.5 rounded-[1px]" />
              <span className="font-medium">{match.competition_code}</span>
            </span>
          )}
          <span className={st.cls}>· {st.label}</span>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {pred?.confidence === "Tinggi" && !match.evaluation && (
            <span
              className="inline-flex items-center gap-0.5 rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300"
              title="Keyakinan Tinggi (Peluang ≥ 60%)"
            >
              <Flame className="h-2.5 w-2.5" />
              Tinggi
            </span>
          )}
          {match.evaluation && (
            <span
              className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                match.evaluation.correct_1x2
                  ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                  : "bg-rose-500/15 text-rose-300 border border-rose-500/30"
              }`}
            >
              {match.evaluation.correct_1x2 ? (
                <>
                  <CheckCircle2 className="h-3 w-3" />
                  {match.evaluation.correct_score ? "Tepat Skor" : "Tepat 1X2"}
                </>
              ) : (
                <>
                  <XCircle className="h-3 w-3" />
                  Meleset
                </>
              )}
            </span>
          )}
        </div>
      </div>

      {/* Middle Scoreboard Rows: Full club names readable on 360px mobile! */}
      <div className="grid grid-cols-[1fr_auto] items-center gap-3 mb-3.5">
        <Link href={`/match/${encodeURIComponent(match.id)}`} aria-label={`${match.home.name} vs ${match.away.name}`} className="absolute inset-0 rounded-xl" />
        <div className="space-y-2 min-w-0">
          {/* Home Team Row */}
          <div className="flex items-center gap-2.5 min-w-0">
            <TeamBadge
              abbreviation={match.home.abbreviation}
              colorPrimary={match.home.color_primary}
              colorSecondary={match.home.color_secondary}
              size="sm"
              name={match.home.name}
            />
            <span
              className={`text-sm truncate transition-colors group-hover:text-white ${
                isFinishedOrLive && (match.home_score ?? 0) > (match.away_score ?? 0)
                  ? "font-bold text-white"
                  : "font-medium text-slate-200"
              }`}
            >
              {match.home.name}
            </span>
            {onToggleFavTeam && (
              <button
                type="button"
                onClick={(e) => onToggleFavTeam(match.home.id, e)}
                aria-label={`Favoritkan ${match.home.name}`}
                aria-pressed={homeFav}
                className={`relative z-10 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded transition-colors ${
                  homeFav ? "text-amber-400" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Star className={`h-3.5 w-3.5 ${homeFav ? "fill-amber-400" : ""}`} />
              </button>
            )}
          </div>

          {/* Away Team Row */}
          <div className="flex items-center gap-2.5 min-w-0">
            <TeamBadge
              abbreviation={match.away.abbreviation}
              colorPrimary={match.away.color_primary}
              colorSecondary={match.away.color_secondary}
              size="sm"
              name={match.away.name}
            />
            <span
              className={`text-sm truncate transition-colors group-hover:text-white ${
                isFinishedOrLive && (match.away_score ?? 0) > (match.home_score ?? 0)
                  ? "font-bold text-white"
                  : "font-medium text-slate-200"
              }`}
            >
              {match.away.name}
            </span>
            {onToggleFavTeam && (
              <button
                type="button"
                onClick={(e) => onToggleFavTeam(match.away.id, e)}
                aria-label={`Favoritkan ${match.away.name}`}
                aria-pressed={awayFav}
                className={`relative z-10 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded transition-colors ${
                  awayFav ? "text-amber-400" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Star className={`h-3.5 w-3.5 ${awayFav ? "fill-amber-400" : ""}`} />
              </button>
            )}
          </div>
        </div>

        {/* Right Column: Live/Final Score + Predicted Score Callout */}
        <div className="flex items-center gap-2.5 shrink-0">
          {isFinishedOrLive && (
            <div className="flex flex-col items-end justify-between space-y-2 pr-2 border-r border-slate-800 font-mono tabular-nums text-sm">
              <span
                className={
                  (match.home_score ?? 0) >= (match.away_score ?? 0)
                    ? "font-extrabold text-white"
                    : "font-medium text-slate-400"
                }
              >
                {match.home_score ?? 0}
              </span>
              <span
                className={
                  (match.away_score ?? 0) >= (match.home_score ?? 0)
                    ? "font-extrabold text-white"
                    : "font-medium text-slate-400"
                }
              >
                {match.away_score ?? 0}
              </span>
            </div>
          )}

          {pred && topScore && (
            <div className="flex flex-col items-end text-right">
              <span className={`rounded border px-2 py-0.5 text-[11px] font-bold font-mono tabular-nums ${favColor}`}>
                {favText}
              </span>
              <span className="mt-1 text-[11px] text-slate-400 font-mono tabular-nums">
                Skor <strong className="text-slate-100">{topScore}</strong>
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Bottom Row: Segmented ProbBar + xG expectation */}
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
          <div className="mt-2 flex items-center justify-between text-[10px] text-slate-400 font-mono">
            <span>
              xG Model: {pred.lambda_home.toFixed(2)} – {pred.lambda_away.toFixed(2)}
            </span>
            <span>
              Elo {Math.round(match.home.elo_rating)} vs {Math.round(match.away.elo_rating)}
            </span>
          </div>
        </div>
      ) : (
        <div className="pt-2 border-t border-slate-800/80 text-xs text-slate-400">
          Menghitung probabilitas…
        </div>
      )}
    </div>
  );
}
