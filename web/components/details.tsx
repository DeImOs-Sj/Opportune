// Everything known about one scholarship. Used in the expandable list rows and on /s/[id].
// No hooks: works as a server or client component.

import { formatDate } from "@/lib/dates";
import { whoCanApply } from "@/lib/eligibility";
import {
  awardText,
  coversList,
  deadlineText,
  googleCalendarUrl,
  levelsText,
  nameOf,
  type Countries,
} from "@/lib/format";
import type { Scholarship } from "@/lib/types";

export function Details({ s, countries, showPageLink = true }: { s: Scholarship; countries: Countries; showPageLink?: boolean }) {
  const covers = coversList(s);
  const award = awardText(s);
  const calendar = googleCalendarUrl(s, `/s/${s.id}`);
  const who = whoCanApply(s, (c) => nameOf(countries, c));

  return (
    <>
      <div className="detail-grid">
        <div>
          <h3>Funding</h3>
          <p>{s.money}</p>
          {covers.length ? (
            <ul className="covers">
              {covers.map((c) => (
                <li key={c.name} className={c.yes ? "" : "no"}>{c.name}</li>
              ))}
            </ul>
          ) : null}
          {award ? <p>Award: {award}</p> : null}
          {s.coverage_pct !== null && s.funding_type !== "full" && s.funding_type !== "salaried" ? (
            <p>Covers about {s.coverage_pct}% of typical study and living costs.</p>
          ) : null}
          {s.stackable ? <p>Can be combined with other awards.</p> : null}
        </div>

        <div>
          <h3>Seats</h3>
          {s.seats ? (
            <>
              <p>{s.seats.label}</p>
              {s.seats.unofficial ? <p className="note">The provider doesn&apos;t publish this number; it comes from listing sites.</p> : null}
              {s.seats.source ? <p><a href={s.seats.source} target="_blank" rel="noopener noreferrer">Where this number comes from</a></p> : null}
            </>
          ) : (
            <p>Not published.</p>
          )}
        </div>

        <div>
          <h3>Who can apply</h3>
          <ul>
            {who.map((w) => <li key={w}>{w}</li>)}
          </ul>
          <p>{levelsText(s.levels)}</p>
          {s.fields.length ? <p>Fields: {s.fields.join(", ")}</p> : null}
          {s.women_only ? <p>Women only.</p> : null}
        </div>

        <div>
          <h3>Dates</h3>
          <p>Deadline: {deadlineText(s)}{s.deadline_tz ? ` (${s.deadline_tz})` : ""}</p>
          {s.opens_on ? <p>Applications open: {s.is_estimate ? "about " : ""}{formatDate(s.opens_on, s.date_precision)}</p> : null}
          {s.is_estimate ? <p className="note">Estimated from the usual yearly window; not yet confirmed for this cycle.</p> : null}
          <p>Status: {s.status_label}</p>
        </div>
      </div>

      {s.evidence_quote ? (
        <blockquote className="quote">
          “{s.evidence_quote}”
          <cite>
            {s.source_tier === "official" ? "From the official page" : "From our research notes"}
            {s.last_verified ? `, checked ${formatDate(s.last_verified)}` : ""}
          </cite>
        </blockquote>
      ) : null}
      {s.notes ? <p className="note">{s.notes}</p> : null}
      {s.strings_attached ? <p className="note warn">Conditions: {s.strings_attached}</p> : null}
      {s.conflict_note ? <p className="note warn">Sources disagree: {s.conflict_note}</p> : null}
      {s.source_tier === "aggregator" ? <p className="note warn">Found on a listing site and not yet confirmed on an official page.</p> : null}

      <div className="actions">
        {s.official_url ? (
          <a className="button primary" href={s.official_url} target="_blank" rel="noopener noreferrer">Open the official page</a>
        ) : null}
        {calendar ? (
          <a className="button" href={calendar} target="_blank" rel="noopener noreferrer">Add deadline to Google Calendar</a>
        ) : null}
        {showPageLink ? <a className="button" href={`/s/${s.id}`}>Open this scholarship&apos;s page</a> : null}
      </div>
    </>
  );
}
