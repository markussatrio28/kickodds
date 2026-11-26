const TZ_WIB = "Asia/Jakarta";

function toDate(iso: string): Date {
  return new Date(iso);
}

/** YYYY-MM-DD in Asia/Jakarta (WIB, UTC+7) */
export function getWibDateKey(iso: string | Date): string {
  const d = typeof iso === "string" ? toDate(iso) : iso;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: TZ_WIB,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(d);
  const y = parts.find((p) => p.type === "year")?.value ?? "2026";
  const m = parts.find((p) => p.type === "month")?.value ?? "01";
  const day = parts.find((p) => p.type === "day")?.value ?? "01";
  return `${y}-${m}-${day}`;
}

/** HH:mm WIB */
export function formatWibTime(iso: string): string {
  const d = toDate(iso);
  const hhmm = new Intl.DateTimeFormat("id-ID", {
    timeZone: TZ_WIB,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  })
    .format(d)
    .replace(".", ":");
  return `${hhmm} WIB`;
}

/** True when kickoff falls between 00:00 and 05:59 WIB (PRD US-01) */
export function isDiniHariWib(iso: string): boolean {
  const d = toDate(iso);
  const hourStr = new Intl.DateTimeFormat("en-GB", {
    timeZone: TZ_WIB,
    hour: "2-digit",
    hour12: false,
  }).format(d);
  const h = Number(hourStr) % 24;
  return h >= 0 && h <= 5;
}

/** e.g. "Kam, 26 Nov" */
export function formatWibShortDate(isoOrDateKey: string): string {
  const d = isoOrDateKey.length === 10 ? new Date(`${isoOrDateKey}T12:00:00+07:00`) : toDate(isoOrDateKey);
  return new Intl.DateTimeFormat("id-ID", {
    timeZone: TZ_WIB,
    weekday: "short",
    day: "numeric",
    month: "short",
  }).format(d);
}

/** e.g. "Kamis, 26 November 2026" */
export function formatWibFullDate(isoOrDateKey: string): string {
  const d = isoOrDateKey.length === 10 ? new Date(`${isoOrDateKey}T12:00:00+07:00`) : toDate(isoOrDateKey);
  return new Intl.DateTimeFormat("id-ID", {
    timeZone: TZ_WIB,
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(d);
}

/** e.g. "26 Nov 11:45 WIB" */
export function formatWibTimestamp(iso: string): string {
  const d = toDate(iso);
  const datePart = new Intl.DateTimeFormat("id-ID", {
    timeZone: TZ_WIB,
    day: "numeric",
    month: "short",
  }).format(d);
  return `${datePart} ${formatWibTime(iso)}`;
}

/** Relative label for date tabs: Kemarin / Hari ini / Besok / weekday */
export function getRelativeWibDayLabel(dateKey: string, todayKey: string): string {
  const t0 = new Date(`${todayKey}T12:00:00+07:00`).getTime();
  const t1 = new Date(`${dateKey}T12:00:00+07:00`).getTime();
  const diffDays = Math.round((t1 - t0) / 86400000);
  if (diffDays === 0) return "Hari Ini";
  if (diffDays === 1) return "Besok";
  if (diffDays === -1) return "Kemarin";
  return formatWibShortDate(dateKey);
}
