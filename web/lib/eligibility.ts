// Can someone with this passport apply? Mirrors radar/analyze.py:eligibility().

import type { Scholarship } from "./types";

export type Eligibility = "eligible" | "unknown" | "not_eligible";

export function eligibility(
  s: Scholarship,
  passport: string | null,
  groups: Record<string, string[]>,
  unknownTags: string[],
): Eligibility {
  const tags = new Set(s.eligible_nationalities.length ? s.eligible_nationalities : ["LISTED"]);
  if (tags.has("ALL")) return "eligible";
  if (!passport) return "unknown";
  const nat = passport.toUpperCase();
  if (tags.has(nat)) return "eligible";
  if (tags.has("NON_EEA") && !(groups.EEA ?? []).includes(nat)) return "eligible";
  for (const [tag, members] of Object.entries(groups)) {
    if (tags.has(tag) && members.includes(nat)) return "eligible";
  }
  if (unknownTags.some((t) => tags.has(t))) return "unknown";
  return "not_eligible";
}

const GROUP_NAMES: Record<string, string> = {
  ALL: "Any nationality",
  NON_EEA: "Students from outside the EEA",
  EEA: "EEA citizens",
  ASEAN: "ASEAN nationals",
  AFRICA: "African nationals",
  ARAB: "Arab nationals",
  DEVELOPING: "Developing countries (list on the official page)",
  COMMONWEALTH: "Commonwealth countries (list on the official page)",
  LISTED: "A list of countries on the official page",
  PARTNER: "Partner countries (list on the official page)",
};

export function whoCanApply(s: Scholarship, countryName: (code: string) => string): string[] {
  const tags = s.eligible_nationalities.length ? s.eligible_nationalities : ["LISTED"];
  return tags.map((t) => GROUP_NAMES[t] ?? countryName(t));
}

export const ELIGIBILITY_TEXT: Record<Eligibility, string> = {
  eligible: "You can apply",
  unknown: "Check eligibility",
  not_eligible: "Not open to your passport",
};
