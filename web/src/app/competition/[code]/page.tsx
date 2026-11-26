import Link from "next/link";
import { notFound } from "next/navigation";
import { CountryFlag } from "@/components/CountryFlag";
import { MatchCard } from "@/components/MatchCard";
import { TeamBadge } from "@/components/TeamBadge";
import { COMP_MAP, COMPETITIONS } from "@/lib/competitions";
import { getAllMatches, getStandings } from "@/lib/db";

export const revalidate = 300;

export default async function CompetitionPage({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  const { code } = await params;
  const upper = code.toUpperCase();
  const comp = COMP_MAP[upper];
  if (!comp) notFound();

  const [standings, matches] = await Promise.all([
    getStandings(upper),
    getAllMatches(upper),
  ]);

  return (
    <div className="space-y-6">
      {/* Competition Switcher */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1 scrollbar-thin">
        {COMPETITIONS.map((c) => {
          const active = c.code === upper;
          return (
            <Link
              key={c.code}
              href={`/competition/${c.code}`}
              className={`shrink-0 inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition-colors ${
                active
                  ? "bg-sky-500/20 text-sky-200 border-sky-400/60"
                  : "bg-[#111827] text-slate-300 border-slate-800 hover:border-slate-700"
              }`}
            >
              <CountryFlag code={c.flag_code} />
              <span>{c.code}</span>
            </Link>
          );
        })}
      </div>

      {/* Header */}
      <div className="flex items-center gap-3">
        <CountryFlag code={comp.flag_code} className="w-8 h-5 rounded" />
        <div>
          <h1 className="text-xl sm:text-2xl font-extrabold text-white">{comp.name}</h1>
          <p className="text-xs text-slate-400">
            {comp.country} · Klasemen & Jadwal Pertandingan (WIB)
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Standings Table */}
        <section className="lg:col-span-7 rounded-2xl border border-slate-800 bg-[#111827] p-4 sm:p-5">
          <h2 className="text-sm font-bold text-white mb-3">Klasemen Sementara</h2>
          {standings.length === 0 ? (
            <p className="text-xs text-slate-500 py-6 text-center">
              Klasemen belum tersedia untuk kompetisi ini.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="text-slate-400 border-b border-slate-800 text-left">
                  <tr>
                    <th className="py-2 pr-2">#</th>
                    <th className="py-2 pr-3">Tim</th>
                    <th className="py-2 px-1.5 text-center">M</th>
                    <th className="py-2 px-1.5 text-center">Mn</th>
                    <th className="py-2 px-1.5 text-center">S</th>
                    <th className="py-2 px-1.5 text-center">K</th>
                    <th className="py-2 px-1.5 text-center hidden sm:table-cell">GM:GK</th>
                    <th className="py-2 px-1.5 text-center">SG</th>
                    <th className="py-2 pl-2 text-right">Poin</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {standings.map((s) => (
                    <tr key={s.team_id} className="hover:bg-slate-800/30">
                      <td className="py-2.5 pr-2 font-mono text-slate-400">{s.rank}</td>
                      <td className="py-2.5 pr-3">
                        <div className="flex items-center gap-2 min-w-0">
                          <TeamBadge
                            abbreviation={s.team_abbr}
                            colorPrimary={s.color_primary}
                            colorSecondary={s.color_secondary}
                            size="sm"
                          />
                          <span className="font-medium text-slate-100 truncate">{s.team_short}</span>
                        </div>
                      </td>
                      <td className="py-2.5 px-1.5 text-center font-mono text-slate-300">{s.played}</td>
                      <td className="py-2.5 px-1.5 text-center font-mono text-slate-300">{s.won}</td>
                      <td className="py-2.5 px-1.5 text-center font-mono text-slate-400">{s.drawn}</td>
                      <td className="py-2.5 px-1.5 text-center font-mono text-slate-400">{s.lost}</td>
                      <td className="py-2.5 px-1.5 text-center font-mono text-slate-400 hidden sm:table-cell">
                        {s.gf}:{s.ga}
                      </td>
                      <td className="py-2.5 px-1.5 text-center font-mono text-slate-300">
                        {s.gd > 0 ? `+${s.gd}` : s.gd}
                      </td>
                      <td className="py-2.5 pl-2 text-right font-mono font-bold text-white">
                        {s.points}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Matches for this competition */}
        <section className="lg:col-span-5 space-y-3">
          <h2 className="text-sm font-bold text-white">
            Pertandingan {comp.code} ({matches.length})
          </h2>
          {matches.length === 0 ? (
            <div className="rounded-2xl border border-slate-800 bg-[#111827] p-6 text-center text-xs text-slate-400">
              Belum ada jadwal {comp.name} dalam rentang 7 hari ke depan.
            </div>
          ) : (
            <div className="space-y-3">
              {matches.map((m) => (
                <MatchCard key={m.id} match={m} />
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
