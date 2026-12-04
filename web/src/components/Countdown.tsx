"use client";

import { useEffect, useState } from "react";
import type { MatchListItem } from "@/lib/types";

export function Countdown({ kickoffUtc, status }: { kickoffUtc: string; status: MatchListItem["status"] }) {
  const [label, setLabel] = useState<string>("");

  useEffect(() => {
    if (status !== "SCHEDULED" && status !== "LINEUP_READY") return;
    const update = () => {
      const diffMs = new Date(kickoffUtc).getTime() - Date.now();
      if (diffMs <= 0) {
        setLabel("Menunggu pembaruan status");
        return;
      }
      const totalMin = Math.floor(diffMs / 60000);
      const days = Math.floor(totalMin / (60 * 24));
      const hrs = Math.floor((totalMin % (60 * 24)) / 60);
      const mins = totalMin % 60;
      if (days > 0) setLabel(`Mulai dalam ${days}h ${hrs}j ${mins}m`);
      else if (hrs > 0) setLabel(`Mulai dalam ${hrs} jam ${mins} menit`);
      else setLabel(`Mulai dalam ${mins} menit`);
    };
    update();
    const id = setInterval(update, 30000);
    return () => clearInterval(id);
  }, [kickoffUtc, status]);

  if (status === "POSTPONED") return <span className="text-xs font-semibold text-amber-300">Ditunda</span>;
  if ((status !== "SCHEDULED" && status !== "LINEUP_READY") || !label) return null;
  return (
    <span className="inline-block rounded-full border border-sky-500/30 bg-sky-500/10 px-3 py-0.5 text-[11px] font-semibold text-sky-300 font-mono">
      {label}
    </span>
  );
}
