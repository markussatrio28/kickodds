import React from "react";

interface TeamBadgeProps {
  abbreviation: string;
  colorPrimary: string;
  colorSecondary: string;
  size?: "sm" | "md" | "lg";
  name?: string;
}

const SIZES = {
  sm: { box: 28, font: 9 },
  md: { box: 36, font: 11 },
  lg: { box: 56, font: 16 },
};

function getContrastText(hex: string): string {
  const c = hex.replace("#", "");
  if (c.length !== 6) return "#FFFFFF";
  const r = parseInt(c.slice(0, 2), 16);
  const g = parseInt(c.slice(2, 4), 16);
  const b = parseInt(c.slice(4, 6), 16);
  const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
  return lum > 0.62 ? "#0F172A" : "#FFFFFF";
}

/** Copyright-free custom SVG club shield (PRD §13: initials + club colors). */
export function TeamBadge({
  abbreviation,
  colorPrimary,
  colorSecondary,
  size = "md",
  name,
}: TeamBadgeProps) {
  const { box, font } = SIZES[size];
  const abbr = (abbreviation || "FC").toUpperCase().slice(0, 3);
  const textColor = getContrastText(colorPrimary);

  return (
    <svg
      width={box}
      height={box}
      viewBox="0 0 48 48"
      aria-label={name ? `Lencana ${name}` : `Lencana ${abbr}`}
      className="shrink-0 select-none drop-shadow-sm"
    >
      <path
        d="M24 3 L42 10 V24 C42 35 34 42 24 45 C14 42 6 35 6 24 V10 Z"
        fill={colorPrimary}
        stroke={colorSecondary}
        strokeWidth="2.5"
      />
      <path
        d="M24 5.5 L39.5 11.5 V24 C39.5 33.4 32.5 39.8 24 42.4 V5.5 Z"
        fill="#FFFFFF"
        fillOpacity="0.09"
      />
      <text
        x="24"
        y="27"
        textAnchor="middle"
        fill={textColor}
        fontSize={abbr.length === 3 ? font + 1.5 : font + 3}
        fontWeight="800"
        fontFamily="system-ui, -apple-system, sans-serif"
        letterSpacing="0.03em"
      >
        {abbr}
      </text>
    </svg>
  );
}
