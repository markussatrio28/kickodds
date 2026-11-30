import React from "react";
import type { MatchDetail } from "@/lib/types";

interface MetricRowProps {
  label: string;
  homeDisplay: string;
  awayDisplay: string;
  homeRatio: number; // 0..100
}

function MetricRow({ label, homeDisplay, awayDisplay, homeRatio }: MetricRowProps) {
  const clamped = Math.max(12, Math.min(88, Math.round(homeRatio)));
  const awayRatio = 100 - clamped;

  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <span className={`font-mono tabular-nums ${clamped >= 50 ? "font-bold text-blue-300" : "text-slate-400"}`}>
          {homeDisplay}
        </span>
        <span className="text-[11px] font-medium text-slate-400">{label}</span>
        <span className={`font-mono tabular-nums ${awayRatio > 50 ? "font-bold text-orange-300" : "text-slate-400"}`}>
          {awayDisplay}
        </span>
      </div>
      <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-slate-800 gap-[2px]">
        <div style={{ width: `${clamped}%` }} className="bg-blue-500 rounded-l-full" />
        <div style={{ width: `${awayRatio}%` }} className="bg-orange-500 rounded-r-full" />
      </div>
    </div>
  );
}

export function TeamComparisonBars({ match }: { match: MatchDetail }) {
  const pred = match.prediction;
  const homeElo = Math.round(match.home.elo_rating);
  const awayElo = Math.round(match.away.elo_rating);
  const eloShare = 50 + Math.max(-35, Math.min(35, (homeElo - awayElo) / 8));

  const homePts5 = match.home_form.reduce((s, f) => s + (f.result === "W" ? 3 : f.result === "D" ? 1 : 0), 0);
  const awayPts5 = match.away_form.reduce((s, f) => s + (f.result === "W" ? 3 : f.result === "D" ? 1 : 0), 0);
  const ptsShare = homePts5 + awayPts5 > 0 ? (homePts5 / (homePts5 + awayPts5)) * 100 : 50;

  const homeGf5 = match.home_form.length
    ? match.home_form.reduce((s, f) => s + f.gf, 0) / match.home_form.length
    : 0;
  const awayGf5 = match.away_form.length
    ? match.away_form.reduce((s, f) => s + f.gf, 0) / match.away_form.length
    : 0;
  const gfShare = homeGf5 + awayGf5 > 0 ? (homeGf5 / (homeGf5 + awayGf5)) * 100 : 50;

  const stHome = match.standings_context.find((s) => s.team_id === match.home.id);
  const stAway = match.standings_context.find((s) => s.team_id === match.away.id);
  const ppgHome = stHome && stHome.played > 0 ? stHome.points / stHome.played : null;
  const ppgAway = stAway && stAway.played > 0 ? stAway.points / stAway.played : null;

  return (
    <div className="rounded-xl border border-slate-800 bg-[#111724] p-5 space-y-4">
      <div className="flex items-center justify-between border-b border-slate-800 pb-2.5">
        <span className="text-xs font-bold text-blue-400">{match.home.short_name}</span>
        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
          Perbandingan Kekuatan Data
        </h3>
        <span className="text-xs font-bold text-orange-400">{match.away.short_name}</span>
      </div>

      <div className="space-y-3.5">
        <MetricRow
          label="Rating Kekuatan Elo"
          homeDisplay={String(homeElo)}
          awayDisplay={String(awayElo)}
          homeRatio={eloShare}
        />

        {pred && (
          <MetricRow
            label="Proyeksi Gol Laga Ini (xG Model)"
            homeDisplay={pred.lambda_home.toFixed(2)}
            awayDisplay={pred.lambda_away.toFixed(2)}
            homeRatio={
              pred.lambda_home + pred.lambda_away > 0
                ? (pred.lambda_home / (pred.lambda_home + pred.lambda_away)) * 100
                : 50
            }
          />
        )}

        {(match.home_form.length > 0 || match.away_form.length > 0) && (
          <>
            <MetricRow
              label="Poin 5 Laga Terakhir"
              homeDisplay={`${homePts5} poin`}
              awayDisplay={`${awayPts5} poin`}
              homeRatio={ptsShare}
            />
            <MetricRow
              label="Rata-rata Gol Dicetak (5 Laga)"
              homeDisplay={`${homeGf5.toFixed(1)}/laga`}
              awayDisplay={`${awayGf5.toFixed(1)}/laga`}
              homeRatio={gfShare}
            />
          </>
        )}

        {ppgHome !== null && ppgAway !== null && (
          <MetricRow
            label="Poin per Laga di Klasemen"
            homeDisplay={`${ppgHome.toFixed(2)} (#${stHome!.rank})`}
            awayDisplay={`${ppgAway.toFixed(2)} (#${stAway!.rank})`}
            homeRatio={ppgHome + ppgAway > 0 ? (ppgHome / (ppgHome + ppgAway)) * 100 : 50}
          />
        )}
      </div>
    </div>
  );
}
