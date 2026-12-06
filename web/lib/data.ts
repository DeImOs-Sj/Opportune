import raw from "@/data/radar.json";
import type { RadarData, Scholarship } from "./types";

export const data = raw as unknown as RadarData;

export function getScholarship(id: string): Scholarship | undefined {
  return data.items.find((s) => s.id === id);
}

export function countryName(code: string): string {
  const c = data.countries[code];
  return c ? `${c.flag} ${c.name}`.trim() : code;
}

export const FULL: ReadonlySet<string> = new Set(["full", "salaried"]);

/** Public URL of the deployed site, for links in emails and metadata. */
export function siteUrl(): string {
  if (process.env.SITE_URL) return process.env.SITE_URL.replace(/\/$/, "");
  if (process.env.VERCEL_PROJECT_PRODUCTION_URL) return `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}`;
  return "";
}
