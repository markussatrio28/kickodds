import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, Calendar, CheckCircle2, MapPin, Moon, XCircle } from "lucide-react";
import { Countdown } from "@/components/Countdown";
import { CountryFlag } from "@/components/CountryFlag";
import { MatchDetailTabs } from "@/components/MatchDetailTabs";
import { TeamBadge } from "@/components/TeamBadge";
import { getMatchDetail } from "@/lib/db";
import { formatWibFullDate, formatWibTime, isDiniHariWib } from "@/lib/time";

export const revalidate = 120;

export default async function MatchDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const match = await getMatchDetail(decodeURIComponent(id));
  if (!match) notFound();

  const diniHari = isDiniHariWib(match.kickoff_utc);
  const wibDate = formatWibFullDate(match.kickoff_utc);
  const wibTime = formatWibTime(match.kickoff_utc);

  return (
    <div className="space-y-6">
      {/* Breadcrumb */}
      <div className="flex items-center justify-between gap-2 text-xs">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-slate-400 hover:text-sky-300 transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          Kembali ke Jadwal
        </Link>
        <Link
          href={`/competition/${match.competition_code}`}
          className="inline-flex items-center gap-1.5 rounded-full border border-slate-800 bg-[#111827] px-3 py-1 text-slate-300 hover:border-sky-500/40"
        >
          <CountryFlag code={match.flag_code} />
          <span>{match.competition_name}</span>
        </Link>
      </div>

      {/* Match Hero Header */}
      <section className="rounded-2xl border border-slate-800 bg-gradient-to-b from-[#131D33] to-[#111827] p-5 sm:p-7">
        <div className="flex flex-wrap items-center justify-center gap-2 text-xs text-slate-400 mb-5">
          <span className="inline-flex items-center gap-1.5">
            <Calendar className="h-3.5 w-3.5 text-sky-400" />
            {wibDate} · <strong className="font-mono text-white">{wibTime}</strong>
          </span>
          {diniHari && (
            <span className="inline-flex items-center gap-1 rounded-full border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 text-[10px] font-semibold text-indigo-300">
              <Moon className="h-2.5 w-2.5" /> Dini hari WIB
            </span>
          )}
          {match.venue && (
            <span className="inline-flex items-center gap-1">
              <MapPin className="h-3.5 w-3.5 text-slate-400" />
              {match.venue}
              {match.city ? `, ${match.city}` : ""}
            </span>
          )}
        </div>

        <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 sm:gap-6">
          {/* Home Team */}
          <div className="flex flex-col items-center text-center gap-2">
            <TeamBadge
              abbreviation={match.home.abbreviation}
              colorPrimary={match.home.color_primary}
              colorSecondary={match.home.color_secondary}
              size="lg"
              name={match.home.name}
            />
            <div>
              <h1 className="text-sm sm:text-lg font-extrabold text-white leading-tight">
                {match.home.name}
              </h1>
              <p className="text-[11px] text-slate-400 font-mono">
                Kandang · Elo {Math.round(match.home.elo_rating)}
              </p>
            </div>
          </div>

          {/* Center Score / Countdown */}
          <div className="flex flex-col items-center gap-2">
            {match.status === "FINISHED" || match.status === "LIVE" ? (
              <>
                <div className="font-mono tabular-nums text-3xl sm:text-5xl font-black text-white tracking-wider">
                  {match.home_score ?? 0} - {match.away_score ?? 0}
                </div>
                <span className="rounded-full bg-slate-800 px-3 py-0.5 text-[11px] font-semibold text-slate-300">
                  {match.status === "LIVE" ? "Sedang Berlangsung" : "Skor Akhir"}
                </span>
                {match.evaluation && (
                  <span
                    className={`inline-flex items-center gap-1 text-xs font-semibold ${
                      match.evaluation.correct_1x2 ? "text-emerald-400" : "text-rose-400"
                    }`}
                  >
                    {match.evaluation.correct_1x2 ? (
                      <>
                        <CheckCircle2 className="h-4 w-4" />
                        {match.evaluation.correct_score ? "Tepat Skor" : "Tepat 1X2; skor meleset"} ({match.evaluation.predicted_score})
                      </>
                    ) : (
                      <>
                        <XCircle className="h-4 w-4" />
                        Prediksi Meleset ({match.evaluation.predicted_score})
                      </>
                    )}
                  </span>
                )}
              </>
            ) : (
              <>
                <span className="text-2xl sm:text-3xl font-black text-slate-600">VS</span>
                <Countdown kickoffUtc={match.kickoff_utc} status={match.status} />
              </>
            )}

            {match.leg === 2 && match.agg_home != null && match.agg_away != null && (
              <span className="rounded-md bg-indigo-500/15 border border-indigo-400/30 px-2.5 py-0.5 text-[11px] font-mono text-indigo-200">
                Agregat Leg 1: {match.agg_home} - {match.agg_away}
              </span>
            )}
          </div>

          {/* Away Team */}
          <div className="flex flex-col items-center text-center gap-2">
            <TeamBadge
              abbreviation={match.away.abbreviation}
              colorPrimary={match.away.color_primary}
              colorSecondary={match.away.color_secondary}
              size="lg"
              name={match.away.name}
            />
            <div>
              <h2 className="text-sm sm:text-lg font-extrabold text-white leading-tight">
                {match.away.name}
              </h2>
              <p className="text-[11px] text-slate-400 font-mono">
                Tandang · Elo {Math.round(match.away.elo_rating)}
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Interactive 5 Tabs */}
      <MatchDetailTabs match={match} />
    </div>
  );
}
