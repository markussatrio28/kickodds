export default function RootLoading() {
  return (
    <div className="space-y-5" aria-busy="true" aria-label="Memuat jadwal pertandingan">
      <div className="h-24 rounded-xl border border-slate-800 bg-[#111724] animate-pulse" />
      <div className="h-20 rounded-xl border border-slate-800 bg-[#111724] animate-pulse" />
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="h-36 rounded-xl border border-slate-800 bg-[#111724] animate-pulse" />
        ))}
      </div>
    </div>
  );
}
