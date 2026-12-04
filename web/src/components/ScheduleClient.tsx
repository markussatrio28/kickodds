"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { CalendarDays, ChevronDown, ChevronRight, Flame, Search, Star, X } from "lucide-react";
import { COMP_MAP, COMPETITIONS } from "@/lib/competitions";
import { formatWibFullDate, getRelativeWibDayLabel, getWibDateKey } from "@/lib/time";
import type { MatchListItem } from "@/lib/types";
import { CountryFlag } from "./CountryFlag";
import { MatchCard } from "./MatchCard";

const COMP_STORAGE_KEY = "kickodds_selected_comps_v1";
const FAV_STORAGE_KEY = "kickodds_fav_teams_v1";

interface ScheduleClientProps {
  matches: MatchListItem[];
  todayWibKey: string;
}

export function ScheduleClient({ matches, todayWibKey }: ScheduleClientProps) {
  const [selectedDate, setSelectedDate] = useState<string>("ALL_UPCOMING");
  const [selectedComps, setSelectedComps] = useState<string[]>([]);
  const [favTeams, setFavTeams] = useState<string[]>([]);
  const [onlyFavs, setOnlyFavs] = useState(false);
  const [onlyHighConf, setOnlyHighConf] = useState(false);
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});
  const [search, setSearch] = useState("");
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    try {
      const savedComps = localStorage.getItem(COMP_STORAGE_KEY);
      if (savedComps) {
        const parsed = JSON.parse(savedComps);
        if (Array.isArray(parsed)) setSelectedComps(parsed);
      }
      const savedFavs = localStorage.getItem(FAV_STORAGE_KEY);
      if (savedFavs) {
        const parsedF = JSON.parse(savedFavs);
        if (Array.isArray(parsedF)) setFavTeams(parsedF);
      }
    } catch {
      // ignore storage errors
    }
    setHydrated(true);
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    try {
      localStorage.setItem(COMP_STORAGE_KEY, JSON.stringify(selectedComps));
    } catch {
      // ignore
    }
  }, [selectedComps, hydrated]);

  useEffect(() => {
    if (!hydrated) return;
    try {
      localStorage.setItem(FAV_STORAGE_KEY, JSON.stringify(favTeams));
    } catch {
      // ignore
    }
  }, [favTeams, hydrated]);

  const toggleFavTeam = (teamId: string, e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setFavTeams((prev) =>
      prev.includes(teamId) ? prev.filter((id) => id !== teamId) : [...prev, teamId]
    );
  };

  const dateTabs = useMemo(() => {
    return Array.from(new Set(matches.map((m) => getWibDateKey(m.kickoff_utc)))).sort();
  }, [matches]);

  const dateFilteredMatches = useMemo(() => {
    if (selectedDate === "ALL_UPCOMING") {
      return matches.filter((m) => m.status === "LIVE" || ((m.status === "SCHEDULED" || m.status === "LINEUP_READY") && getWibDateKey(m.kickoff_utc) >= todayWibKey));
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
      if (onlyFavs && !favTeams.includes(m.home.id) && !favTeams.includes(m.away.id)) return false;
      if (onlyHighConf && m.prediction?.confidence !== "Tinggi") return false;
      if (q) {
        const hay = `${m.home.name} ${m.home.short_name} ${m.home.abbreviation} ${m.away.name} ${m.away.short_name} ${m.away.abbreviation} ${m.competition_name} ${m.competition_code}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [dateFilteredMatches, selectedComps, onlyFavs, favTeams, onlyHighConf, search]);

  // Group by WIB Date -> Competition (sorted by competition sort_order)
  const groupedSchedule = useMemo(() => {
    const dateMap = new Map<string, Map<string, MatchListItem[]>>();
    for (const m of filteredMatches) {
      const dk = getWibDateKey(m.kickoff_utc);
      if (!dateMap.has(dk)) dateMap.set(dk, new Map());
      const compMap = dateMap.get(dk)!;
      const list = compMap.get(m.competition_code) ?? [];
      list.push(m);
      compMap.set(m.competition_code, list);
    }

    const sortedDates = Array.from(dateMap.entries()).sort(([a], [b]) =>
      selectedDate === "ALL_RECENT" ? b.localeCompare(a) : a.localeCompare(b)
    );

    return sortedDates.map(([dateKey, compMap]) => {
      const comps = Array.from(compMap.entries()).sort(
        ([ca], [cb]) => (COMP_MAP[ca]?.sort_order ?? 99) - (COMP_MAP[cb]?.sort_order ?? 99)
      );
      return { dateKey, comps, total: comps.reduce((s, [, arr]) => s + arr.length, 0) };
    });
  }, [filteredMatches, selectedDate]);

  const toggleComp = (code: string) => {
    setSelectedComps((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]
    );
  };

  const toggleCollapse = (key: string) => {
    setCollapsedGroups((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const resetFilters = () => {
    setSelectedComps([]);
    setOnlyFavs(false);
    setOnlyHighConf(false);
    setSearch("");
  };

  const hasActiveFilters = selectedComps.length > 0 || onlyFavs || onlyHighConf || Boolean(search.trim());

  return (
    <div className="space-y-4">
      {/* Control Surface: Date Strip + Search + Smart Quick Toggles */}
      <div className="rounded-xl border border-slate-800/90 bg-[#111724] p-3 sm:p-4 space-y-3">
        {/* Date Tabs */}
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-thin" role="group" aria-label="Pilih tanggal pertandingan">
          <button
            type="button"
            aria-pressed={selectedDate === "ALL_UPCOMING"}
            onClick={() => setSelectedDate("ALL_UPCOMING")}
            className={`shrink-0 inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors border ${
              selectedDate === "ALL_UPCOMING"
                ? "bg-sky-500 text-slate-950 border-sky-400"
                : "bg-slate-900/70 text-slate-300 border-slate-800 hover:border-slate-700"
            }`}
          >
            <CalendarDays className="h-3.5 w-3.5" />
            Mendatang
          </button>

          <button
            type="button"
            aria-pressed={selectedDate === "ALL_RECENT"}
            onClick={() => setSelectedDate("ALL_RECENT")}
            className={`shrink-0 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors border ${
              selectedDate === "ALL_RECENT"
                ? "bg-sky-500 text-slate-950 border-sky-400"
                : "bg-slate-900/70 text-slate-300 border-slate-800 hover:border-slate-700"
            }`}
          >
            Hasil Selesai
          </button>

          <div className="h-4 w-px bg-slate-800 shrink-0 mx-0.5" />

          {dateTabs.map((dk) => {
            const active = selectedDate === dk;
            const label = getRelativeWibDayLabel(dk, todayWibKey);
            return (
              <button
                key={dk}
                type="button"
                    aria-pressed={active}
                onClick={() => setSelectedDate(dk)}
                className={`shrink-0 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors border ${
                  active
                    ? "bg-sky-500/20 text-sky-300 border-sky-500/50 font-semibold"
                    : "bg-slate-900/50 text-slate-400 border-slate-800/80 hover:text-slate-200 hover:border-slate-700"
                }`}
              >
                {label}
              </button>
            );
          })}
        </div>

        {/* Competition Chips + Quick Smart Filters + Search */}
        <div className="flex flex-col lg:flex-row gap-2.5 lg:items-center lg:justify-between pt-1 border-t border-slate-800/70">
          <div className="flex flex-wrap items-center gap-1.5">
            {/* High-Confidence Quick Toggle */}
            <button
              type="button"
              aria-pressed={onlyHighConf}
              onClick={() => setOnlyHighConf((v) => !v)}
              className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors ${
                onlyHighConf
                  ? "bg-emerald-500/20 text-emerald-200 border-emerald-400/60"
                  : "bg-slate-900/70 text-slate-300 border-slate-800 hover:border-slate-600"
              }`}
            >
              <Flame className="h-3.5 w-3.5 text-emerald-400" />
              Keyakinan Tinggi
            </button>

            {/* Favorites Quick Toggle */}
            <button
              type="button"
              aria-pressed={onlyFavs}
              onClick={() => setOnlyFavs((v) => !v)}
              className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors ${
                onlyFavs
                  ? "bg-amber-500/20 text-amber-200 border-amber-400/60"
                  : "bg-slate-900/70 text-slate-300 border-slate-800 hover:border-slate-600"
              }`}
            >
              <Star className={`h-3.5 w-3.5 text-amber-400 ${favTeams.length > 0 ? "fill-amber-400" : ""}`} />
              Favorit {favTeams.length > 0 ? `(${favTeams.length})` : ""}
            </button>

            <div className="h-4 w-px bg-slate-800 hidden sm:block mx-0.5" />

            {COMPETITIONS.map((c) => {
              const active = selectedComps.includes(c.code);
              const cnt = compCounts[c.code] ?? 0;
              return (
                <button
                  key={c.code}
                  type="button"
                  aria-pressed={active}
                  onClick={() => toggleComp(c.code)}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
                    active
                      ? "bg-sky-500/20 text-sky-200 border-sky-400/60"
                      : cnt === 0
                      ? "bg-slate-900/30 text-slate-400 border-slate-800/60 hover:border-slate-700"
                      : "bg-slate-900/70 text-slate-300 border-slate-800 hover:border-slate-600"
                  }`}
                >
                  <CountryFlag code={c.flag_code} className="w-4 h-2.5 rounded-[1px]" />
                  <span>{c.code}</span>
                  {cnt > 0 && <span className="font-mono text-[10px] text-slate-400">{cnt}</span>}
                </button>
              );
            })}

            {hasActiveFilters && (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-slate-400 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
                Reset
              </button>
            )}
          </div>

          {/* Team Search */}
          <div className="relative w-full lg:w-60 shrink-0">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Cari klub (mis. Arsenal, Inter)..."
              aria-label="Cari klub atau kompetisi"
              className="w-full rounded-lg border border-slate-800 bg-slate-900/90 py-1.5 pl-8 pr-7 text-xs text-slate-100 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none"
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch("")}
                aria-label="Hapus pencarian"
                className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Status Summary Bar */}
      <div className="flex items-center justify-between px-1 text-xs text-slate-400">
        <span>
          Menampilkan <strong className="font-mono text-slate-200">{filteredMatches.length}</strong> pertandingan
          {onlyHighConf ? " berkeyakinan tinggi (≥ 60%)" : ""}
          {onlyFavs ? " dari tim favorit Anda" : ""}
        </span>
        <span className="text-[11px] text-slate-400 hidden sm:inline">
          Klik ikon ★ pada nama klub untuk menyimpan favorit
        </span>
      </div>

      {/* Grouped Schedule: Date -> Competition */}
      {groupedSchedule.length === 0 ? (
        <div role="status" className="rounded-xl border border-slate-800 bg-[#111724] p-10 text-center">
          <p className="text-sm font-semibold text-slate-200">
            {onlyFavs && favTeams.length === 0
              ? "Anda belum menandai tim favorit."
              : "Tidak ada pertandingan yang cocok dengan filter saat ini."}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            {onlyFavs && favTeams.length === 0
              ? "Klik ikon bintang (★) di samping nama tim pada kartu pertandingan untuk menyimpannya."
              : "Coba ubah tab tanggal atau klik Reset filter."}
          </p>
          {hasActiveFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="mt-4 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
            >
              Reset Semua Filter
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-7">
          {groupedSchedule.map(({ dateKey, comps, total }) => (
            <section key={dateKey} className="space-y-3.5">
              {/* Date Sticky Header */}
              <div className="flex items-center justify-between border-b border-slate-800 pb-2">
                <h2 className="text-sm font-bold text-white flex items-center gap-2">
                  <span className="h-2 w-2 rounded-sm bg-sky-400" />
                  {formatWibFullDate(dateKey)}
                  <span className="text-xs font-normal text-slate-400">WIB</span>
                </h2>
                <span className="text-xs font-mono text-slate-400">{total} laga</span>
              </div>

              {/* Competition Groups */}
              <div className="space-y-3">
                {comps.map(([compCode, items]) => {
                  const comp = COMP_MAP[compCode];
                  const groupKey = `${dateKey}_${compCode}`;
                  const isCollapsed = Boolean(collapsedGroups[groupKey]);

                  return (
                    <div
                      key={groupKey}
                      className="rounded-xl border border-slate-800/70 bg-[#0D131F] overflow-hidden"
                    >
                      {/* League Header Strip */}
                      <div className="flex items-center justify-between px-3.5 py-2.5 bg-[#121A2A] border-b border-slate-800/70">
                        <button
                          type="button"
                          onClick={() => toggleCollapse(groupKey)}
                          aria-expanded={!isCollapsed}
                          className="flex items-center gap-2.5 text-left min-w-0 flex-1 group"
                        >
                          {isCollapsed ? (
                            <ChevronRight className="h-4 w-4 text-slate-400 shrink-0" />
                          ) : (
                            <ChevronDown className="h-4 w-4 text-slate-400 shrink-0" />
                          )}
                          <CountryFlag code={comp?.flag_code ?? "eu"} />
                          <span className="text-xs sm:text-sm font-bold text-slate-100 group-hover:text-sky-300 truncate">
                            {comp?.name ?? compCode}
                          </span>
                          <span className="text-[11px] text-slate-400 hidden sm:inline">
                            · {comp?.country}
                          </span>
                        </button>

                        <div className="flex items-center gap-3 shrink-0">
                          <Link
                            href={`/competition/${compCode}`}
                            className="text-[11px] font-medium text-sky-400 hover:underline hidden sm:inline"
                          >
                            Klasemen
                          </Link>
                          <span className="rounded bg-slate-800/90 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                            {items.length}
                          </span>
                        </div>
                      </div>

                      {!isCollapsed && (
                        <div className="p-3 grid grid-cols-1 md:grid-cols-2 gap-3">
                          {items.map((m) => (
                            <MatchCard
                              key={m.id}
                              match={m}
                              showLeagueHeader={false}
                              favTeams={favTeams}
                              onToggleFavTeam={toggleFavTeam}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
