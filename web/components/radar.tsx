"use client";

import { useMemo, useState, useSyncExternalStore } from "react";
import { Details } from "@/components/details";
import { addDays, daysBetween, formatDate, relativeDays, shortDate, todayIn } from "@/lib/dates";
import { ELIGIBILITY_TEXT, eligibility, type Eligibility } from "@/lib/eligibility";
import { deadlineText, fundingClass, hostsText, levelsText, nameOf, seatsShort } from "@/lib/format";
import { ISO_COUNTRIES, usePrefs, type Prefs } from "@/lib/prefs";
import type { RadarData, Scholarship } from "@/lib/types";

const HORIZON = 120;
const LIVE = new Set(["open", "closing_soon", "upcoming", "expected", "rolling", "disputed"]);
type View = "mine" | "rest" | "all";
type Sort = "deadline" | "mine" | "seats";

/** Where a scholarship can be used, relative to the visitor's countries (lower = better, null = not theirs). */
function countryRank(s: Scholarship, prefs: Prefs, eea: string[]): number | null {
  if (!prefs.countries.length) return null;
  let best: number | null = null;
  s.host_countries.forEach((h) => {
    const i = prefs.countries.indexOf(h);
    if (i >= 0 && (best === null || i < best)) best = i;
  });
  if (best !== null) return best;
  // Portable awards work anywhere; Europe-wide ones work if you picked a European country.
  if (s.host_countries.includes("ANY")) return prefs.countries.length;
  if (s.host_countries.includes("EU") && prefs.countries.some((c) => eea.includes(c))) return prefs.countries.length;
  return null;
}

const noSubscribe = () => () => {};
const localToday = () => todayIn(Intl.DateTimeFormat().resolvedOptions().timeZone);

function regionName(code: string): string {
  try {
    return new Intl.DisplayNames(["en"], { type: "region" }).of(code) ?? code;
  } catch {
    return code;
  }
}

export function Radar({ data }: { data: RadarData }) {
  const [prefs, setPrefs] = usePrefs();
  // Server HTML uses the data's date; the browser switches to its real date after loading.
  const today = useSyncExternalStore(noSubscribe, localToday, () => data.generated);

  const [chosenView, setView] = useState<View | null>(null);
  const [country, setCountry] = useState("");
  const [funding, setFunding] = useState("fp");
  const [status, setStatus] = useState("live");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>("deadline");
  const [hideIneligible, setHideIneligible] = useState(false);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [tip, setTip] = useState<{ x: number; text: string } | null>(null);

  // Visitors with countries start on their own tab; without countries only "All" exists.
  const hasCountries = prefs.countries.length > 0;
  const view: View = !hasCountries ? "all" : chosenView ?? "mine";

  const eea = useMemo(() => data.nationality_groups.EEA ?? [], [data]);
  const countries = data.countries;
  const hostCodes = useMemo(() => Object.keys(countries).filter((c) => c !== "ANY" && c !== "INT"), [countries]);

  const enriched = useMemo(
    () =>
      data.items.map((s) => ({
        s,
        rank: countryRank(s, prefs, eea),
        elig: eligibility(s, prefs.passport, data.nationality_groups, data.unknown_nationality_tags) as Eligibility,
        days: s.deadline ? daysBetween(today, s.deadline) : null,
      })),
    [data, prefs, eea, today],
  );

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    const rows = enriched.filter(({ s, rank, elig }) => {
      if (view === "mine" && rank === null) return false;
      if (view === "rest" && rank !== null) return false;
      if (country && !s.host_countries.includes(country)) return false;
      if (prefs.level && s.levels.length && !s.levels.includes(prefs.level)) return false;
      const fc = fundingClass(s);
      if (funding === "full" && fc !== "full") return false;
      if (funding === "fp" && fc === "loan") return false;
      if (funding === "partial" && fc !== "partial") return false;
      if (status === "live" && !LIVE.has(s.status)) return false;
      if (status === "soon" && !(s.deadline && s.date_precision === "day" && daysBetween(today, s.deadline) >= 0 && daysBetween(today, s.deadline) <= 30)) return false;
      if (hideIneligible && elig === "not_eligible") return false;
      if (q && !`${s.name} ${s.provider ?? ""} ${s.fields.join(" ")} ${s.notes ?? ""} ${hostsText(s, countries)}`.toLowerCase().includes(q)) return false;
      return true;
    });
    const byDeadline = (a: (typeof rows)[number], b: (typeof rows)[number]) => {
      const ka = a.days === null ? 1e6 : a.days < 0 ? 1e5 - a.days : a.days;
      const kb = b.days === null ? 1e6 : b.days < 0 ? 1e5 - b.days : b.days;
      return ka - kb || a.s.name.localeCompare(b.s.name);
    };
    return rows.sort((a, b) => {
      if (sort === "seats") return (b.s.seats?.count ?? -1) - (a.s.seats?.count ?? -1) || byDeadline(a, b);
      if (sort === "mine") {
        const ra = a.rank ?? 999, rb = b.rank ?? 999;
        const fa = fundingClass(a.s) === "full" ? 0 : 1, fb = fundingClass(b.s) === "full" ? 0 : 1;
        return ra - rb || fa - fb || byDeadline(a, b);
      }
      return byDeadline(a, b);
    });
  }, [enriched, view, country, prefs.level, funding, status, hideIneligible, query, sort, today, countries]);

  const runway = shown.filter(({ s, days }) => s.deadline && days !== null && days >= 0 && days <= HORIZON && LIVE.has(s.status));
  const next = shown.find(({ s, days }) => days !== null && days >= 0 && s.date_precision === "day" && !s.is_estimate);
  const soonCount = shown.filter(({ s, days }) => days !== null && days >= 0 && days <= data.closing_soon_days && s.date_precision === "day").length;

  function toggle(id: string) {
    setOpen((prev) => {
      const nextSet = new Set(prev);
      if (nextSet.has(id)) nextSet.delete(id);
      else nextSet.add(id);
      return nextSet;
    });
  }

  function jumpTo(id: string) {
    setOpen((prev) => new Set(prev).add(id));
    requestAnimationFrame(() => {
      const el = document.getElementById(`s-${id}`);
      el?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
      el?.querySelector("button")?.focus({ preventScroll: true });
    });
  }

  const months: { left: number; label: string }[] = [];
  for (let d = 1; d <= HORIZON; d++) {
    const iso = addDays(today, d);
    if (iso.endsWith("-01") && d / HORIZON < 0.96) months.push({ left: (d / HORIZON) * 100, label: shortDate(iso).month });
  }

  return (
    <>
      <section className="hero">
        <h1>Funding for study abroad, ordered by deadline.</h1>
        <p className="lede">
          {hasCountries ? (
            <>
              <strong>{enriched.filter((e) => e.rank !== null && LIVE.has(e.s.status) && e.s.funding_type !== "loan" && (!prefs.level || !e.s.levels.length || e.s.levels.includes(prefs.level))).length} scholarships</strong>{" "}
              can be used in your countries.{" "}
            </>
          ) : (
            <>
              <strong>{data.items.filter((s) => LIVE.has(s.status) && s.funding_type !== "loan").length} scholarships</strong> across {hostCodes.length} countries,
              with deadlines, seats and what each one pays for.{" "}
            </>
          )}
          {next ? (
            <>
              The next deadline in this list is <strong>{next.s.name}</strong> on {formatDate(next.s.deadline!)},{" "}
              {relativeDays(next.days!)}.
            </>
          ) : null}
        </p>
        <CountryPicker prefs={prefs} setPrefs={setPrefs} codes={hostCodes} countries={countries} />
      </section>

      <section className="runway" aria-label={`Deadlines in the next ${HORIZON} days`}>
        <div
          className="runway-track"
          style={{ ["--soon" as string]: `${(data.closing_soon_days / HORIZON) * 100}%` }}
          onMouseLeave={() => setTip(null)}
        >
          <div className="runway-today"><span>Today</span></div>
          {runway.map(({ s, days }) => {
            const count = s.seats?.count ?? null;
            const h = count ? Math.min(100, 26 + 74 * (Math.log10(count) / Math.log10(5000))) : 34;
            const left = (days! / HORIZON) * 100;
            const label = `${s.name}, ${deadlineText(s)} (${relativeDays(days!)}), ${seatsShort(s)}`;
            return (
              <button
                key={s.id}
                type="button"
                className={`mark ${fundingClass(s) === "full" ? "" : "partial"} ${count ? "" : "unknown-seats"} ${s.is_estimate || s.date_precision === "month" ? "estimate" : ""}`}
                style={{ left: `${left}%`, height: `${h}%` }}
                aria-label={label}
                onMouseEnter={() => setTip({ x: left, text: label })}
                onFocus={() => setTip({ x: left, text: label })}
                onBlur={() => setTip(null)}
                onClick={() => jumpTo(s.id)}
              />
            );
          })}
          {months.map((m) => (
            <span key={m.label + m.left} className="runway-month" style={{ left: `${m.left}%` }}>{m.label}</span>
          ))}
          {tip ? <div className="runway-tip" style={{ left: `clamp(120px, ${tip.x}%, calc(100% - 120px))` }}>{tip.text}</div> : null}
        </div>
        <div className="runway-key">
          <span><i className="key-swatch" />Fully funded</span>
          <span><i className="key-swatch partial" />Partial funding</span>
          <span>Taller = more seats</span>
          <span><i className="key-swatch unknown" />Seats not published</span>
          <span><i className="key-swatch estimate" />Estimated date</span>
          <span>{soonCount} closing within {data.closing_soon_days} days (shaded)</span>
        </div>
      </section>

      <div className="controls">
        <div className="views" role="group" aria-label="Which countries">
          {hasCountries ? (
            <>
              <button type="button" aria-pressed={view === "mine"} onClick={() => setView("mine")}>Your countries</button>
              <button type="button" aria-pressed={view === "rest"} onClick={() => setView("rest")}>Everywhere else</button>
            </>
          ) : null}
          <button type="button" aria-pressed={view === "all"} onClick={() => setView("all")}>All countries</button>
        </div>
        <div className="filters">
          <select aria-label="Country" value={country} onChange={(e) => setCountry(e.target.value)}>
            <option value="">Any country</option>
            {Object.keys(countries).map((c) => <option key={c} value={c}>{nameOf(countries, c)}</option>)}
          </select>
          <select aria-label="Funding" value={funding} onChange={(e) => setFunding(e.target.value)}>
            <option value="full">Fully funded only</option>
            <option value="fp">Full and partial funding</option>
            <option value="partial">Partial funding only</option>
            <option value="all">Everything, including loans</option>
          </select>
          <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="live">Open, upcoming or expected</option>
            <option value="soon">Closing within 30 days</option>
            <option value="any">Any status</option>
          </select>
          <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
            <option value="deadline">Soonest deadline first</option>
            {hasCountries ? <option value="mine">Your country order</option> : null}
            <option value="seats">Most seats first</option>
          </select>
          {prefs.passport ? (
            <label>
              <input type="checkbox" checked={hideIneligible} onChange={(e) => setHideIneligible(e.target.checked)} />
              Hide ones not open to my passport
            </label>
          ) : null}
          <input type="search" aria-label="Search" placeholder="Search by name, university or field" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
      </div>

      <p className="count" aria-live="polite">{shown.length} {shown.length === 1 ? "scholarship" : "scholarships"}</p>
      {shown.length ? (
        <ol className="ledger">
          {shown.map(({ s, days, elig }) => (
            <Entry key={s.id} s={s} days={days} elig={prefs.passport ? elig : null} open={open.has(s.id)} onToggle={() => toggle(s.id)} data={data} soonDays={data.closing_soon_days} />
          ))}
        </ol>
      ) : (
        <p className="empty">
          No scholarships match these filters. Try &ldquo;All countries&rdquo; or &ldquo;Any status&rdquo;, or clear the search.
        </p>
      )}
    </>
  );
}

function Entry({ s, days, elig, open, onToggle, data, soonDays }: {
  s: Scholarship; days: number | null; elig: Eligibility | null; open: boolean; onToggle: () => void; data: RadarData; soonDays: number;
}) {
  const vague = !s.deadline || s.date_precision === "month" || s.is_estimate;
  const urgent = days !== null && days >= 0 && days <= soonDays && !vague;
  const fc = fundingClass(s);
  const date = s.deadline ? shortDate(s.deadline) : null;
  return (
    <li className="entry" id={`s-${s.id}`}>
      <button type="button" className="entry-head" aria-expanded={open} aria-controls={`d-${s.id}`} onClick={onToggle}>
        <span className={`when ${urgent ? "urgent" : ""} ${vague ? "vague" : ""}`}>
          {date && !(s.date_precision === "month") ? (
            <>
              <span className="when-day">{s.is_estimate ? "~" : ""}{date.day}</span>
              <span className="when-month">{date.month} {s.deadline!.slice(0, 4)}</span>
            </>
          ) : date ? (
            <>
              <span className="when-day">~{date.month}</span>
              <span className="when-month">{s.deadline!.slice(0, 4)}</span>
            </>
          ) : (
            <span className="when-day">{s.status === "rolling" ? "Rolling" : "TBA"}</span>
          )}
          {days !== null && !vague && days >= 0 && days <= 90 ? <span className="when-left">{relativeDays(days)}</span> : null}
          {days !== null && days < 0 ? <span className="when-left">closed</span> : null}
        </span>
        <span>
          <span className="title">{s.name}</span>
          <span className="who">
            <span>{s.provider}</span>
            <span>{hostsText(s, data.countries)}</span>
            <span>{levelsText(s.levels)}</span>
          </span>
        </span>
        <span className="facts">
          <span className={`money ${fc}`}>{fc === "full" ? s.funding_label : s.money}</span>
          <span className="seats" title={s.seats?.label}>
            {s.seats?.count ? <><b>{s.seats.unofficial ? "~" : ""}{s.seats.count.toLocaleString("en")}</b> seats</> : seatsShort(s)}
          </span>
          {elig && elig !== "eligible" ? <span className={`tag ${elig === "not_eligible" ? "warn" : "amber"}`}>{ELIGIBILITY_TEXT[elig]}</span> : null}
          {s.women_only ? <span className="tag">Women only</span> : null}
          {s.status === "disputed" ? <span className="tag warn">Sources disagree</span> : null}
        </span>
      </button>
      {open ? (
        <div className="detail" id={`d-${s.id}`}>
          <Details s={s} countries={data.countries} />
        </div>
      ) : null}
    </li>
  );
}

function CountryPicker({ prefs, setPrefs, codes, countries }: {
  prefs: Prefs; setPrefs: (p: Partial<Prefs>) => void; codes: string[]; countries: RadarData["countries"];
}) {
  const remaining = codes.filter((c) => !prefs.countries.includes(c));
  const move = (i: number) => {
    const list = [...prefs.countries];
    [list[i - 1], list[i]] = [list[i], list[i - 1]];
    setPrefs({ countries: list });
  };
  return (
    <div className="picker">
      <div className="picker-row">
        <span className="picker-label" id="your-countries">Your countries</span>
        <ol className="chips" aria-labelledby="your-countries">
          {prefs.countries.map((c, i) => (
            <li key={c} className="chip">
              <span className="chip-rank">{i + 1}</span>
              {nameOf(countries, c)}
              {i > 0 ? (
                <button type="button" onClick={() => move(i)} aria-label={`Move ${nameOf(countries, c)} up`}>↑</button>
              ) : null}
              <button type="button" onClick={() => setPrefs({ countries: prefs.countries.filter((x) => x !== c) })} aria-label={`Remove ${nameOf(countries, c)}`}>×</button>
            </li>
          ))}
        </ol>
        <select
          aria-label="Add a country"
          value=""
          onChange={(e) => e.target.value && setPrefs({ countries: [...prefs.countries, e.target.value] })}
        >
          <option value="">{prefs.countries.length ? "Add another country" : "Add a country you want to study in"}</option>
          {remaining.map((c) => <option key={c} value={c}>{nameOf(countries, c)}</option>)}
        </select>
      </div>
      <div className="picker-row">
        <label>
          Level{" "}
          <select value={prefs.level} onChange={(e) => setPrefs({ level: e.target.value as Prefs["level"] })}>
            <option value="">Any</option>
            <option value="bachelor">Bachelor&apos;s</option>
            <option value="master">Master&apos;s</option>
            <option value="phd">PhD</option>
          </select>
        </label>
        <label>
          Your passport{" "}
          <select value={prefs.passport ?? ""} onChange={(e) => setPrefs({ passport: e.target.value || null })}>
            <option value="">Not set</option>
            {ISO_COUNTRIES.map((c) => ({ c, n: regionName(c) }))
              .sort((a, b) => a.n.localeCompare(b.n))
              .map(({ c, n }) => <option key={c} value={c}>{n}</option>)}
          </select>
        </label>
        <span className="picker-note">Saved in this browser only.</span>
      </div>
    </div>
  );
}
