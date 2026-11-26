"use client";

import { useEffect, useState } from "react";

export function Countdown({ kickoffUtc }: { kickoffUtc: string }) {
  const [label, setLabel] = useState<string>("");

  useEffect(() => {
    const update = () => {
      const diffMs = new Date(kickoffUtc).getTime() - Date.now();
      if (diffMs <= 0) {
        setLabel("Segera / Sedang berlangsung");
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
  }, [kickoffUtc]);

  if (!label) return null;
  return (
    <span className="inline-block rounded-full border border-sky-500/30 bg-sky-500/10 px-3 py-0.5 text-[11px] font-semibold text-sky-300 font-mono">
      {label}
    </span>
  );
}
