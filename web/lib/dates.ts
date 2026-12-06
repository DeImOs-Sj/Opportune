// Date helpers for the "YYYY-MM-DD" strings in radar.json. All maths is done in UTC days,
// so time zones and daylight saving never shift a deadline by one.

const DAY = 86_400_000;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function toUtc(iso: string): number {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return Date.UTC(y, m - 1, d);
}

export function daysBetween(fromIso: string, toIso: string): number {
  return Math.round((toUtc(toIso) - toUtc(fromIso)) / DAY);
}

export function addDays(iso: string, days: number): string {
  return new Date(toUtc(iso) + days * DAY).toISOString().slice(0, 10);
}

/** Today's date in a time zone, as YYYY-MM-DD. */
export function todayIn(timeZone: string, now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

export function weekdayOf(iso: string): string {
  return ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"][new Date(toUtc(iso)).getUTCDay()];
}

export function formatDate(iso: string, precision: "day" | "month" = "day"): string {
  const d = new Date(toUtc(iso));
  const month = MONTHS[d.getUTCMonth()];
  return precision === "month" ? `${month} ${d.getUTCFullYear()}` : `${d.getUTCDate()} ${month} ${d.getUTCFullYear()}`;
}

export function shortDate(iso: string): { day: string; month: string } {
  const d = new Date(toUtc(iso));
  return { day: String(d.getUTCDate()), month: MONTHS[d.getUTCMonth()] };
}

/** "in 5 days", "today", "2 days ago". */
export function relativeDays(n: number): string {
  if (n === 0) return "today";
  if (n === 1) return "tomorrow";
  if (n === -1) return "yesterday";
  return n > 0 ? `in ${n} days` : `${-n} days ago`;
}
