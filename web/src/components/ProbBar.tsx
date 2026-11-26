import React from "react";

interface ProbBarProps {
  pHome: number;
  pDraw: number;
  pAway: number;
  homeLabel?: string;
  awayLabel?: string;
  compact?: boolean;
}

/** Accessible 3-segment 1X2 bar: Home=Blue, Draw=Slate, Away=Orange (PRD §10, §12). */
export function ProbBar({
  pHome,
  pDraw,
  pAway,
  homeLabel = "Kandang",
  awayLabel = "Tandang",
  compact = false,
}: ProbBarProps) {
  const maxVal = Math.max(pHome, pDraw, pAway);

  return (
    <div className="w-full" aria-label={`Peluang: ${homeLabel} ${pHome}%, Seri ${pDraw}%, ${awayLabel} ${pAway}%`}>
      <div className={`flex items-center justify-between gap-2 ${compact ? "text-xs mb-1.5" : "text-sm mb-2"}`}>
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="w-2 h-2 rounded-full bg-blue-500 shrink-0" />
          <span className="text-slate-400 truncate">{homeLabel}</span>
          <span className={`font-mono tabular-nums font-bold ${pHome === maxVal ? "text-blue-400" : "text-slate-200"}`}>
            {pHome}%
          </span>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <span className="text-slate-500">Seri</span>
          <span className={`font-mono tabular-nums font-semibold ${pDraw === maxVal ? "text-slate-100" : "text-slate-400"}`}>
            {pDraw}%
          </span>
        </div>
        <div className="flex items-center gap-1.5 min-w-0 justify-end">
          <span className={`font-mono tabular-nums font-bold ${pAway === maxVal ? "text-orange-400" : "text-slate-200"}`}>
            {pAway}%
          </span>
          <span className="text-slate-400 truncate">{awayLabel}</span>
          <span className="w-2 h-2 rounded-full bg-orange-500 shrink-0" />
        </div>
      </div>

      <div className={`flex w-full overflow-hidden rounded-full bg-slate-800/90 ${compact ? "h-2" : "h-3"} gap-[2px]`}>
        <div
          style={{ width: `${pHome}%` }}
          className="bg-blue-500 transition-all duration-300"
          title={`${homeLabel}: ${pHome}%`}
        />
        <div
          style={{ width: `${pDraw}%` }}
          className="bg-slate-500 transition-all duration-300"
          title={`Seri: ${pDraw}%`}
        />
        <div
          style={{ width: `${pAway}%` }}
          className="bg-orange-500 transition-all duration-300"
          title={`${awayLabel}: ${pAway}%`}
        />
      </div>
    </div>
  );
}
