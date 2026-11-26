import type { Competition } from "./types";

export const COMPETITIONS: Competition[] = [
  { code: "UCL", name: "UEFA Champions League", country: "Eropa", flag_code: "eu", espn_slug: "uefa.champions", is_knockout_capable: true, sort_order: 1 },
  { code: "UEL", name: "UEFA Europa League", country: "Eropa", flag_code: "eu", espn_slug: "uefa.europa", is_knockout_capable: true, sort_order: 2 },
  { code: "UECL", name: "UEFA Conference League", country: "Eropa", flag_code: "eu", espn_slug: "uefa.europa.conf", is_knockout_capable: true, sort_order: 3 },
  { code: "EPL", name: "Premier League", country: "Inggris", flag_code: "gb-eng", espn_slug: "eng.1", is_knockout_capable: false, sort_order: 4 },
  { code: "BL1", name: "Bundesliga", country: "Jerman", flag_code: "de", espn_slug: "ger.1", is_knockout_capable: false, sort_order: 5 },
  { code: "FL1", name: "Ligue 1", country: "Prancis", flag_code: "fr", espn_slug: "fra.1", is_knockout_capable: false, sort_order: 6 },
  { code: "SA", name: "Serie A", country: "Italia", flag_code: "it", espn_slug: "ita.1", is_knockout_capable: false, sort_order: 7 },
  { code: "PD", name: "La Liga", country: "Spanyol", flag_code: "es", espn_slug: "esp.1", is_knockout_capable: false, sort_order: 8 },
];

export const COMP_MAP: Record<string, Competition> = Object.fromEntries(
  COMPETITIONS.map((c) => [c.code, c])
);
