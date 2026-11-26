import React from "react";

interface CountryFlagProps {
  code: string;
  className?: string;
}

/** Public-domain / MIT-clean inline SVG country & UEFA flags for the 8 competitions (PRD §13). */
export function CountryFlag({ code, className = "w-5 h-3.5 rounded-[2px] shrink-0" }: CountryFlagProps) {
  switch (code) {
    case "gb-eng":
      return (
        <svg viewBox="0 0 24 16" className={className} aria-label="Inggris">
          <rect width="24" height="16" fill="#FFFFFF" />
          <rect x="10.2" width="3.6" height="16" fill="#CE1124" />
          <rect y="6.2" width="24" height="3.6" fill="#CE1124" />
        </svg>
      );
    case "de":
      return (
        <svg viewBox="0 0 24 16" className={className} aria-label="Jerman">
          <rect width="24" height="5.33" fill="#000000" />
          <rect y="5.33" width="24" height="5.34" fill="#DD0000" />
          <rect y="10.67" width="24" height="5.33" fill="#FFCE00" />
        </svg>
      );
    case "fr":
      return (
        <svg viewBox="0 0 24 16" className={className} aria-label="Prancis">
          <rect width="8" height="16" fill="#002395" />
          <rect x="8" width="8" height="16" fill="#FFFFFF" />
          <rect x="16" width="8" height="16" fill="#ED2939" />
        </svg>
      );
    case "it":
      return (
        <svg viewBox="0 0 24 16" className={className} aria-label="Italia">
          <rect width="8" height="16" fill="#009246" />
          <rect x="8" width="8" height="16" fill="#FFFFFF" />
          <rect x="16" width="8" height="16" fill="#CE2B37" />
        </svg>
      );
    case "es":
      return (
        <svg viewBox="0 0 24 16" className={className} aria-label="Spanyol">
          <rect width="24" height="4" fill="#AA151B" />
          <rect y="4" width="24" height="8" fill="#F1BF00" />
          <rect y="12" width="24" height="4" fill="#AA151B" />
        </svg>
      );
    default:
      // Generic Europe / UEFA stars icon (copyright-free)
      return (
        <svg viewBox="0 0 24 16" className={className} aria-label="Eropa">
          <rect width="24" height="16" fill="#003399" />
          {[0, 45, 90, 135, 180, 225, 270, 315].map((deg) => {
            const rad = (deg * Math.PI) / 180;
            const cx = 12 + Math.cos(rad) * 4.8;
            const cy = 8 + Math.sin(rad) * 4.8;
            return <circle key={deg} cx={cx} cy={cy} r="0.9" fill="#FFCC00" />;
          })}
        </svg>
      );
  }
}
