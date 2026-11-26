import React from "react";
import type { LineupData } from "@/lib/types";

interface PitchViewProps {
  teamName: string;
  colorPrimary: string;
  lineup: LineupData | null;
}

export function PitchView({ teamName, colorPrimary, lineup }: PitchViewProps) {
  if (!lineup || lineup.players.length === 0) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 text-center text-xs text-slate-400">
        Susunan pemain untuk <strong className="text-slate-200">{teamName}</strong> belum tersedia.
        Lineup resmi biasanya dirilis ±60 menit sebelum kick-off.
      </div>
    );
  }

  const starters = lineup.players.filter((p) => p.starter);
  const subs = lineup.players.filter((p) => !p.starter);
  const listToShow = starters.length > 0 ? starters : lineup.players.slice(0, 11);

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3 bg-slate-900/80">
        <div>
          <h4 className="text-sm font-bold text-white">{teamName}</h4>
          <p className="text-xs text-slate-400">
            Formasi: <span className="font-mono text-slate-200">{lineup.formation || "Belum dirilis"}</span>
          </p>
        </div>
        <span
          className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${
            lineup.is_official
              ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
              : "bg-amber-500/15 text-amber-300 border-amber-500/30"
          }`}
        >
          {lineup.is_official ? "Lineup Resmi" : "Prediksi Lineup"}
        </span>
      </div>

      {/* Pitch summary grid */}
      <div className="p-4 bg-gradient-to-b from-emerald-950/35 to-slate-950/60">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-emerald-300/80 mb-2.5">
          Starting XI ({listToShow.length})
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {listToShow.map((p, i) => (
            <div
              key={`${p.name}-${i}`}
              className="flex items-center gap-2.5 rounded-lg border border-slate-800/80 bg-[#0D1424]/90 px-3 py-2"
            >
              <span
                style={{ backgroundColor: colorPrimary }}
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full font-mono text-[11px] font-bold text-white ring-1 ring-white/20"
              >
                {p.jersey || i + 1}
              </span>
              <span className="text-xs font-medium text-slate-100 truncate flex-1">{p.name}</span>
              {p.position && (
                <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                  {p.position}
                </span>
              )}
            </div>
          ))}
        </div>

        {subs.length > 0 && (
          <div className="mt-4 pt-3 border-t border-slate-800/70">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-2">
              Cadangan ({subs.length})
            </p>
            <div className="flex flex-wrap gap-1.5">
              {subs.slice(0, 12).map((p, i) => (
                <span
                  key={`${p.name}-sub-${i}`}
                  className="rounded-md border border-slate-800 bg-slate-900/80 px-2 py-1 text-[11px] text-slate-300"
                >
                  {p.jersey ? `#${p.jersey} ` : ""}
                  {p.name}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
