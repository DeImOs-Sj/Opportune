import { addDays, formatDate } from "./dates";
import type { RadarData, Scholarship } from "./types";

export type Countries = RadarData["countries"];

export function nameOf(countries: Countries, code: string): string {
  const c = countries[code];
  if (c) return `${c.flag} ${c.name}`.trim();
  try {
    return new Intl.DisplayNames(["en"], { type: "region" }).of(code) ?? code;
  } catch {
    return code;
  }
}

export function hostsText(s: Scholarship, countries: Countries): string {
  return s.host_countries.map((c) => nameOf(countries, c)).join(", ") || "Country not stated";
}

export function fundingClass(s: Scholarship): "full" | "partial" | "loan" {
  if (s.funding_type === "full" || s.funding_type === "salaried") return "full";
  return s.funding_type === "loan" ? "loan" : "partial";
}

export function levelsText(levels: string[]): string {
  const names: Record<string, string> = { bachelor: "Bachelor's", master: "Master's", phd: "PhD" };
  return levels.length ? levels.map((l) => names[l] ?? l).join(", ") : "Any level";
}

/** Text for the date column / headline: "8 Dec 2026", "about Jan 2027", "Not announced". */
export function deadlineText(s: Scholarship): string {
  if (!s.deadline) return s.status === "rolling" ? "Rolling" : "Not announced";
  const d = formatDate(s.deadline, s.date_precision);
  return s.is_estimate || s.date_precision === "month" ? `About ${d}` : d;
}

const COVER_NAMES: Record<string, string> = {
  tuition: "Tuition fees",
  stipend: "Living stipend",
  flights: "Flights",
  housing: "Housing",
  insurance: "Health insurance",
  travel: "Travel",
  books: "Books",
};

export function coversList(s: Scholarship): { name: string; yes: boolean }[] {
  return Object.entries(s.covers).map(([k, v]) => ({ name: COVER_NAMES[k] ?? k, yes: v }));
}

export function awardText(s: Scholarship): string | null {
  const a = s.award;
  if (!a) return null;
  if (a.period === "pct_tuition") return `${a.amount}% of tuition`;
  const per = { one_time: " once", per_year: " a year", per_month: " a month" }[a.period ?? ""] ?? "";
  return `${a.currency ?? ""} ${a.amount.toLocaleString("en")}${per}`.trim();
}

export function seatsShort(s: Scholarship): string {
  if (!s.seats) return "Seats not published";
  if (s.seats.count) return `${s.seats.unofficial ? "~" : ""}${s.seats.count.toLocaleString("en")} seats`;
  return "Seats vary";
}

/** Google Calendar "add event" link for an all-day deadline. */
export function googleCalendarUrl(s: Scholarship, pageUrl: string): string | null {
  if (!s.deadline || s.date_precision !== "day") return null;
  const start = s.deadline.replaceAll("-", "");
  const end = addDays(s.deadline, 1).replaceAll("-", "");
  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: `Deadline: ${s.name}`,
    dates: `${start}/${end}`,
    details: `${s.money}${s.deadline_tz ? `. Deadline time zone: ${s.deadline_tz}` : ""}\n${s.official_url ?? pageUrl}`,
  });
  return `https://calendar.google.com/calendar/render?${params}`;
}
