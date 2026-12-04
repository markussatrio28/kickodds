import React from "react";

interface ProbBarProps {
  pHome: number;
  pDraw: number;
  pAway: number;
  homeLabel?: string;
  awayLabel?: string;
  compact?: boolean;
}

/** Accessible 3-segment 1X2 bar: Home=Blue, Draw=Slate, Away=Orange. */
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
    <div
      className="w-full"
      role="group"
      aria-label={`Estimasi model: ${homeLabel} ${pHome}%, Seri ${pDraw}%, ${awayLabel} ${pAway}%`}
    >
      <p className="mb-1 text-[10px] text-slate-400">Estimasi model · bukan tingkat keberhasilan teramati</p>
      <div className={`grid grid-cols-3 items-center ${compact ? "text-[11px] mb-1.5" : "text-xs sm:text-sm mb-2"}`}>
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="h-2 w-2 rounded-sm bg-blue-500 shrink-0" />
          <span className="text-slate-400 truncate">{homeLabel}</span>
          <span
            className={`font-mono tabular-nums font-bold ${
              pHome === maxVal ? "text-blue-400" : "text-slate-300"
            }`}
          >
            {pHome}%
          </span>
        </div>

        <div className="flex items-center justify-center gap-1">
          <span className="text-slate-400">Seri</span>
          <span
            className={`font-mono tabular-nums font-semibold ${
              pDraw === maxVal ? "text-slate-100" : "text-slate-400"
            }`}
          >
            {pDraw}%
          </span>
        </div>

        <div className="flex items-center justify-end gap-1.5 min-w-0">
          <span
            className={`font-mono tabular-nums font-bold ${
              pAway === maxVal ? "text-orange-400" : "text-slate-300"
            }`}
          >
            {pAway}%
          </span>
          <span className="text-slate-400 truncate">{awayLabel}</span>
          <span className="h-2 w-2 rounded-sm bg-orange-500 shrink-0" />
        </div>
      </div>

      <div
        className={`flex w-full overflow-hidden rounded-md bg-slate-800/90 ${
          compact ? "h-1.5" : "h-2.5"
        } gap-[2px]`}
      >
        <div
          style={{ width: `${pHome}%` }}
          className={`${pHome === maxVal ? "bg-blue-500" : "bg-blue-500/75"} transition-all duration-300`}
        />
        <div
          style={{ width: `${pDraw}%` }}
          className={`${pDraw === maxVal ? "bg-slate-300" : "bg-slate-500/80"} transition-all duration-300`}
        />
        <div
          style={{ width: `${pAway}%` }}
          className={`${pAway === maxVal ? "bg-orange-500" : "bg-orange-500/75"} transition-all duration-300`}
        />
      </div>
    </div>
  );
}
