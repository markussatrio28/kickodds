import type { Metadata, Viewport } from "next";
import { JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import { Footer } from "@/components/Footer";
import { Navbar } from "@/components/Navbar";
import { LiveRefresh } from "@/components/LiveRefresh";
import { PwaRegister } from "@/components/PwaRegister";
import "./globals.css";

const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-jakarta",
  display: "swap",
});

const mono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: {
    default: "KickOdds — Prediksi Sepak Bola Berbasis Data & Jadwal WIB",
    template: "%s | KickOdds",
  },
  description:
    "Jadwal pertandingan 8 kompetisi besar Eropa dalam WIB lengkap dengan prediksi persentase Menang/Seri/Kalah, prediksi skor, dan penjelasan faktor berbasis data.",
  manifest: "/manifest.json",
  icons: {
    icon: "/icon.svg",
  },
};

export const viewport: Viewport = {
  themeColor: "#090D16",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="id" className={`${jakarta.variable} ${mono.variable} dark`}>
      <body className="min-h-screen flex flex-col antialiased selection:bg-sky-500/30 selection:text-sky-200">
        <PwaRegister />
        <LiveRefresh />
        <Navbar />
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6">{children}</main>
        <Footer />
      </body>
    </html>
  );
}
