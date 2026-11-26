"use client";

import React, { useEffect, useMemo, useState } from "react";
import { CalendarDays, Filter, Search, X } from "lucide-react";
import { COMPETITIONS } from "@/lib/competitions";
import { formatWibFullDate, getRelativeWibDayLabel, getWibDateKey } from "@/lib/time";
import type { MatchListItem } from "@/lib/types";
import { CountryFlag } from "./CountryFlag";
import { MatchCard } from "./MatchCard";

const STORAGE_KEY = "kickodds_selected_comps_v1";

interface ScheduleClientProps {
  matches: MatchListItem[];
  todayWibKey: string;
}

export function ScheduleClient({ matches, todayWibKey }: ScheduleClientProps) {
  const [selectedDate, setSelectedDate] = useState<string>("ALL_UPCOMING");
  const [selectedComps, setSelectedComps] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const [hydrated, setHydrated] = useState(false);

  // Restore saved competition filter from localStorage (PRD US-02)
  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed)) setSelectedComps(parsed);
      }
    } catch {
      // ignore storage errors
    }
    setHydrated(true);
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(selectedComps));
    } catch {
      // ignore
    }
  }, [selectedComps, hydrated]);

  // Extract distinct WIB dates present in matches
  const dateTabs = useMemo(() => {
    const keys = Array.from(new Set(matches.map((m) => getWibDateKey(m.kickoff_utc)))).sort();
    return keys;
  }, [matches]);

  // Competition counts for current date tab
  const dateFilteredMatches = useMemo(() => {
    if (selectedDate === "ALL_UPCOMING") {
      return matches.filter((m) => getWibDateKey(m.kickoff_utc) >= todayWibKey);
    }
    if (selectedDate === "ALL_RECENT") {
      return matches.filter((m) => m.status === "FINISHED");
    }
    return matches.filter((m) => getWibDateKey(m.kickoff_utc) === selectedDate);
  }, [matches, selectedDate, todayWibKey]);

  const compCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const m of dateFilteredMatches) {
      counts[m.competition_code] = (counts[m.competition_code] ?? 0) + 1;
    }
    return counts;
  }, [dateFilteredMatches]);

  const filteredMatches = useMemo(() => {
    const q = search.trim().toLowerCase();
    return dateFilteredMatches.filter((m) => {
      if (selectedComps.length > 0 && !selectedComps.includes(m.competition_code)) return false;
      if (q) {
        const hay = `${m.home.name} ${m.home.short_name} ${m.home.abbreviation} ${m.away.name} ${m.away.short_name} ${m.away.abbreviation} ${m.competition_name} ${m.competition_code}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [dateFilteredMatches, selectedComps, search]);

  // Group by WIB date -> competition
  const groupedByDate = useMemo(() => {
    const map = new Map<string, MatchListItem[]>();
    for (const m of filteredMatches) {
      const dk = getWibDateKey(m.kickoff_utc);
      const list = map.get(dk) ?? [];
      list.push(m);
      map.set(dk, list);
    }
    return Array.from(map.entries()).sort(([a], [b]) =>
      selectedDate === "ALL_RECENT" ? b.localeCompare(a) : a.localeCompare(b)
    );
  }, [filteredMatches, selectedDate]);

  const toggleComp = (code: string) => {
    setSelectedComps((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]
    );
  };

  return (
    <div className="space-y-5">
      {/* Date tabs strip */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1 scrollbar-thin">
        <button
          type="button"
          onClick={() => setSelectedDate("ALL_UPCOMING")}
          className={`shrink-0 inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors border ${
            selectedDate === "ALL_UPCOMING"
              ? "bg-sky-500 text-slate-950 border-sky-400"
              : "bg-[#111827] text-slate-300 border-slate-800 hover:border-slate-700"
          }`}
        >
          <CalendarDays className="h-3.5 w-3.5" />
          Mendatang (7 Hari)
        </button>

        <button
          type="button"
          onClick={() => setSelectedDate("ALL_RECENT")}
          className={`shrink-0 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors border ${
            selectedDate === "ALL_RECENT"
              ? "bg-sky-500 text-slate-950 border-sky-400"
              : "bg-[#111827] text-slate-300 border-slate-800 hover:border-slate-700"
          }`}
        >
          Hasil Terbaru
        </button>

        <div className="h-5 w-px bg-slate-800 shrink-0 mx-0.5" />

        {dateTabs.map((dk) => {
          const active = selectedDate === dk;
          const label = getRelativeWibDayLabel(dk, todayWibKey);
          return (
            <button
              key={dk}
              type="button"
              onClick={() => setSelectedDate(dk)}
              className={`shrink-0 rounded-xl px-3 py-2 text-xs font-semibold transition-colors border ${
                active
                  ? "bg-sky-500/20 text-sky-300 border-sky-500/50"
                  : "bg-[#111827] text-slate-400 border-slate-800/80 hover:text-slate-200 hover:border-slate-700"
              }`}
            >
              {label}
            </button>
          );
        })}
      </div>

      {/* Competition chips + Search bar */}
      <div className="flex flex-col lg:flex-row gap-3 lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 text-xs text-slate-400 mr-1">
            <Filter className="h-3.5 w-3.5" />
            Kompetisi:
          </span>
          {COMPETITIONS.map((c) => {
            const active = selectedComps.includes(c.code);
            const cnt = compCounts[c.code] ?? 0;
            return (
              <button
                key={c.code}
                type="button"
                onClick={() => toggleComp(c.code)}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
                  active
                    ? "bg-sky-500/20 text-sky-200 border-sky-400/60"
                    : "bg-[#111827] text-slate-300 border-slate-800 hover:border-slate-600"
                }`}
              >
                <CountryFlag code={c.flag_code} className="w-4 h-2.5 rounded-[1px]" />
                <span>{c.code}</span>
                {cnt > 0 && (
                  <span className="font-mono text-[10px] text-slate-400">{cnt}</span>
                )}
              </button>
            );
          })}
          {selectedComps.length > 0 && (
            <button
              type="button"
              onClick={() => setSelectedComps([])}
              className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs text-slate-400 hover:text-white"
            >
              <X className="h-3 w-3" />
              Reset
            </button>
          )}
        </div>

        <div className="relative w-full lg:w-64 shrink-0">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Cari tim atau liga..."
            aria-label="Cari tim atau liga"
            className="w-full rounded-xl border border-slate-800 bg-[#111827] py-2 pl-9 pr-8 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
          />
          {search && (
            <button
              type="button"
              onClick={() => setSearch("")}
              aria-label="Hapus pencarian"
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      {/* Match List grouped by WIB Date */}
      {groupedByDate.length === 0 ? (
        <div className="rounded-2xl border border-slate-800 bg-[#111827] p-10 text-center">
          <p className="text-sm font-medium text-slate-300">
            Tidak ada pertandingan yang cocok dengan filter saat ini.
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Coba pilih tab tanggal lain atau reset filter kompetisi.
          </p>
        </div>
      ) : (
        <div className="space-y-8">
          {groupedByDate.map(([dateKey, items]) => (
            <section key={dateKey} className="space-y-3">
              <div className="flex items-center justify-between border-b border-slate-800/80 pb-2">
                <h2 className="text-sm font-bold text-slate-200 flex items-center gap-2">
                  <span className="h-2 w-2 rounded-full bg-sky-400" />
                  {formatWibFullDate(dateKey)}
                  <span className="text-xs font-normal text-slate-500">(WIB)</span>
                </h2>
                <span className="text-xs font-mono text-slate-400">{items.length} laga</span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {items.map((m) => (
                  <MatchCard key={m.id} match={m} />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
