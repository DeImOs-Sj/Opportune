// Shape of web/data/radar.json, written by the Python pipeline (radar/report/export.py).

export type FundingType = "full" | "salaried" | "full_tuition" | "partial" | "loan";
export type Precision = "day" | "month";

export interface Seats {
  count: number | null;
  label: string;
  source: string | null;
  unofficial: boolean;
  quote: string | null;
}

export interface Scholarship {
  id: string;
  name: string;
  provider: string | null;
  provider_type: string | null;
  university: { id: string; name: string; website: string | null } | null;
  host_countries: string[];
  levels: string[];
  fields: string[];
  funding_type: FundingType;
  funding_label: string;
  money: string;
  covers: Record<string, boolean>;
  award: { amount: number; currency: string | null; period: string | null; eur: number | null } | null;
  coverage_pct: number | null;
  stackable: boolean | null;
  strings_attached: string | null;
  eligible_nationalities: string[];
  women_only: boolean;
  status: string;
  status_label: string;
  deadline: string | null;
  deadline_label: string;
  deadline_tz: string | null;
  opens_on: string | null;
  opens_label: string | null;
  date_precision: Precision;
  is_estimate: boolean;
  estimate_basis: string | null;
  seats: Seats | null;
  /** Included in the site owner's reminder emails (from their private profile). */
  remind: boolean;
  official_url: string | null;
  evidence_quote: string | null;
  source_tier: string | null;
  last_verified: string | null;
  conflict_note: string | null;
  notes: string | null;
}

export interface Intake {
  level: string;
  term: string;
  opens: string | null;
  deadline: string | null;
  estimate: boolean;
}

export interface University {
  id: string;
  name: string;
  country: string;
  city: string | null;
  rank: number;
  website: string | null;
  notes: string | null;
  awards: number;
  intakes: Intake[];
}

export interface ReminderSettings {
  days_before: number[];
  opening_days_before: number[];
  weekly_overview: string | false;
  overview_days: number;
}

export interface RadarData {
  schema: number;
  generated: string;
  closing_soon_days: number;
  nationality_groups: Record<string, string[]>;
  unknown_nationality_tags: string[];
  reminders: ReminderSettings;
  countries: Record<string, { name: string; flag: string }>;
  sources: number;
  items: Scholarship[];
  universities: University[];
}
