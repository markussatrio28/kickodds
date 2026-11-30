"use client";

export default function GlobalError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="rounded-xl border border-slate-800 bg-[#111724] p-10 text-center space-y-3">
      <h2 className="text-base font-bold text-white">Gagal memuat data pertandingan</h2>
      <p className="text-xs text-slate-400 max-w-md mx-auto">
        Terjadi gangguan sementara saat mengambil data terbaru. Silakan muat ulang halaman.
      </p>
      <button
        type="button"
        onClick={() => reset()}
        className="rounded-lg bg-sky-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-sky-400 transition-colors"
      >
        Coba Lagi
      </button>
    </div>
  );
}
