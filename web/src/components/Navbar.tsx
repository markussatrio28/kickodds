"use client";

import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { BarChart3, Calendar, Info, Trophy } from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Jadwal", icon: Calendar, match: (p: string) => p === "/" || p.startsWith("/match") },
  { href: "/competition/EPL", label: "Kompetisi", icon: Trophy, match: (p: string) => p.startsWith("/competition") },
  { href: "/track-record", label: "Rekam Jejak", icon: BarChart3, match: (p: string) => p.startsWith("/track-record") },
  { href: "/about", label: "Tentang", icon: Info, match: (p: string) => p.startsWith("/about") },
];

export function Navbar() {
  const pathname = usePathname();

  return (
    <>
      <header className="sticky top-0 z-40 border-b border-slate-800/90 bg-[#090D16]/90 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
          <Link href="/" className="flex items-center gap-2.5 group">
            <Image src="/icon.svg" alt="KickOdds" width={32} height={32} className="h-8 w-8 rounded-lg" />
            <div className="leading-tight">
              <span className="text-base font-extrabold tracking-tight text-white group-hover:text-sky-400 transition-colors">
                Kick<span className="text-sky-400">Odds</span>
              </span>
              <span className="hidden sm:block text-[10px] font-medium text-slate-400 uppercase tracking-wider">
                Analisis & Prediksi Sepak Bola · WIB
              </span>
            </div>
          </Link>

          <nav className="hidden md:flex items-center gap-1" aria-label="Navigasi utama">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = item.match(pathname);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition-colors ${
                    active
                      ? "bg-sky-500/15 text-sky-300 border border-sky-500/30"
                      : "text-slate-300 hover:bg-slate-800/70 hover:text-white border border-transparent"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
              Non-Taruhan · WIB
            </span>
          </div>
        </div>
      </header>

      {/* Mobile bottom tab bar */}
      <nav
        aria-label="Navigasi mobile"
        className="fixed bottom-0 inset-x-0 z-40 border-t border-slate-800 bg-[#090D16]/95 backdrop-blur-md md:hidden"
      >
        <div className="grid grid-cols-4">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = item.match(pathname);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex flex-col items-center justify-center gap-1 py-2.5 text-[11px] font-medium transition-colors ${
                  active ? "text-sky-400" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Icon className="h-4 w-4" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </>
  );
}
