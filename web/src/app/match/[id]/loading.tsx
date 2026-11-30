export default function MatchDetailLoading() {
  return (
    <div className="space-y-5" aria-busy="true" aria-label="Memuat detail pertandingan">
      <div className="h-6 w-44 rounded bg-slate-800 animate-pulse" />
      <div className="h-44 rounded-xl border border-slate-800 bg-[#111724] animate-pulse" />
      <div className="h-10 rounded-lg bg-slate-800/70 animate-pulse" />
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 h-64 rounded-xl border border-slate-800 bg-[#111724] animate-pulse" />
        <div className="h-64 rounded-xl border border-slate-800 bg-[#111724] animate-pulse" />
      </div>
    </div>
  );
}
