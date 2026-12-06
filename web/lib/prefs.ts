"use client";

// Each visitor's own settings: their countries (in order of preference), study level and
// passport. Stored in localStorage only; nothing is sent anywhere.

import { useCallback, useSyncExternalStore } from "react";

export interface Prefs {
  countries: string[];
  level: "" | "bachelor" | "master" | "phd";
  passport: string | null;
}

const KEY = "scholarship-radar:prefs:v1";
const EMPTY: Prefs = { countries: [], level: "", passport: null };
const listeners = new Set<() => void>();
let cachedRaw: string | null | undefined;
let cached: Prefs = EMPTY;

function read(): Prefs {
  let raw: string | null = null;
  try {
    raw = window.localStorage.getItem(KEY);
  } catch {
    return cached;
  }
  if (raw === cachedRaw) return cached;
  cachedRaw = raw;
  try {
    const p = raw ? JSON.parse(raw) : {};
    cached = {
      countries: Array.isArray(p.countries) ? p.countries.filter((c: unknown) => typeof c === "string") : [],
      level: ["bachelor", "master", "phd"].includes(p.level) ? p.level : "",
      passport: typeof p.passport === "string" && /^[A-Z]{2}$/.test(p.passport) ? p.passport : null,
    };
  } catch {
    cached = EMPTY;
  }
  return cached;
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  const onStorage = (e: StorageEvent) => e.key === KEY && cb();
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(cb);
    window.removeEventListener("storage", onStorage);
  };
}

export function usePrefs(): [Prefs, (update: Partial<Prefs>) => void] {
  const prefs = useSyncExternalStore(subscribe, read, () => EMPTY);
  const set = useCallback((update: Partial<Prefs>) => {
    const next = { ...read(), ...update };
    try {
      window.localStorage.setItem(KEY, JSON.stringify(next));
    } catch {
      /* private mode: settings last until the tab closes */
      cachedRaw = JSON.stringify(next);
      cached = next;
    }
    listeners.forEach((l) => l());
  }, []);
  return [prefs, set];
}

/** Every ISO 3166-1 alpha-2 code, for the passport picker. */
export const ISO_COUNTRIES = (
  "AD AE AF AG AI AL AM AO AR AT AU AW AZ BA BB BD BE BF BG BH BI BJ BN BO BR BS BT BW BY BZ CA CD CF CG CH " +
  "CI CL CM CN CO CR CU CV CY CZ DE DJ DK DM DO DZ EC EE EG ER ES ET FI FJ FM FR GA GB GD GE GH GM GN GQ GR GT " +
  "GW GY HK HN HR HT HU ID IE IL IN IQ IR IS IT JM JO JP KE KG KH KI KM KN KP KR KW KZ LA LB LC LI LK LR LS LT " +
  "LU LV LY MA MC MD ME MG MH MK ML MM MN MO MR MT MU MV MW MX MY MZ NA NE NG NI NL NO NP NR NZ OM PA PE PG PH " +
  "PK PL PS PT PW PY QA RO RS RU RW SA SB SC SD SE SG SI SK SL SM SN SO SR SS ST SV SY SZ TD TG TH TJ TL TM TN " +
  "TO TR TT TV TW TZ UA UG US UY UZ VA VC VE VN VU WS XK YE ZA ZM ZW"
).split(" ");
