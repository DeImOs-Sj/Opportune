// Run with: npm test   (Node's built-in test runner; Node 22.18+ runs TypeScript directly)
import assert from "node:assert/strict";
import test from "node:test";
import { composeEmail, dueReminders, overview } from "./reminders.ts";
import type { ReminderSettings, Scholarship } from "./types.ts";

const settings: ReminderSettings = { days_before: [30, 14, 7, 3, 1], opening_days_before: [7, 0], weekly_overview: "monday", overview_days: 45 };

function item(over: Partial<Scholarship>): Scholarship {
  return {
    id: "x", name: "Example Scholarship", provider: "Example U", provider_type: "university", university: null,
    host_countries: ["NL"], levels: ["master"], fields: [], funding_type: "full", funding_label: "Fully funded",
    money: "Fully funded", covers: {}, award: null, coverage_pct: null, stackable: null, strings_attached: null,
    eligible_nationalities: ["ALL"], women_only: false, status: "open", status_label: "Open",
    deadline: "2026-12-10", deadline_label: "10 Dec 2026", deadline_tz: null, opens_on: null, opens_label: null,
    date_precision: "day", is_estimate: false, estimate_basis: null,
    seats: { count: 75, label: "About 75 a year", source: null, unofficial: false, quote: null },
    remind: true, official_url: "https://example.org", evidence_quote: null, source_tier: "seed",
    last_verified: null, conflict_note: null, notes: null, ...over,
  };
}

test("deadline reminders fire only on the configured days", () => {
  const s = item({});
  assert.deepEqual(dueReminders([s], settings, "2026-12-03").map((r) => r.days), [7]);
  assert.equal(dueReminders([s], settings, "2026-12-04").length, 0);
  assert.deepEqual(dueReminders([s], settings, "2026-12-09").map((r) => r.days), [1]);
});

test("items the owner doesn't watch, and closed ones, are skipped", () => {
  assert.equal(dueReminders([item({ remind: false })], settings, "2026-12-03").length, 0);
  assert.equal(dueReminders([item({ status: "discontinued" })], settings, "2026-12-03").length, 0);
});

test("month-level estimates remind once, on the 1st of that month", () => {
  const s = item({ deadline: "2027-01-01", date_precision: "month", is_estimate: true });
  assert.equal(dueReminders([s], settings, "2026-12-25").length, 0);
  assert.equal(dueReminders([s], settings, "2027-01-01")[0].kind, "expected_this_month");
});

test("opening-date reminders", () => {
  const s = item({ deadline: "2027-03-01", opens_on: "2027-02-01" });
  assert.equal(dueReminders([s], settings, "2027-01-25")[0].kind, "opening");
  assert.equal(dueReminders([s], settings, "2027-02-01")[0].kind, "opening");
});

test("weekly overview only on the chosen weekday unless forced", () => {
  const s = item({});
  assert.equal(overview([s], settings, "2026-12-03"), null); // a Thursday
  assert.equal(overview([s], settings, "2026-11-30")?.closing.length, 1); // a Monday
  assert.equal(overview([s], settings, "2026-12-03", true)?.closing.length, 1);
});

test("email text names the scholarship, days left and seats", () => {
  const s = item({});
  const email = composeEmail(dueReminders([s], settings, "2026-12-03"), null, "https://radar.example");
  assert.ok(email);
  assert.equal(email.subject, "Example Scholarship closes in 7 days");
  assert.match(email.text, /About 75 a year/);
  assert.match(email.text, /https:\/\/radar\.example\/s\/x/);
  assert.equal(composeEmail([], null, ""), null);
});

test("html is escaped", () => {
  const s = item({ name: "<script>alert(1)</script>" });
  const email = composeEmail(dueReminders([s], settings, "2026-12-03"), null, "");
  assert.ok(email && !email.html.includes("<script>"));
});
