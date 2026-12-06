// Which reminders are due today, and the email that carries them.
// Pure functions (no I/O), so they're easy to test: see lib/reminders.test.ts.

import { daysBetween, formatDate, weekdayOf } from "./dates.ts";
import type { ReminderSettings, Scholarship } from "./types.ts";

export type ReminderKind = "deadline" | "opening" | "expected_this_month";

export interface Reminder {
  kind: ReminderKind;
  days: number;
  item: Scholarship;
}

export interface Overview {
  closing: { item: Scholarship; days: number }[];
  opening: { item: Scholarship; days: number }[];
}

export interface Email {
  subject: string;
  text: string;
  html: string;
}

const DONE = new Set(["closed", "discontinued"]);

function watched(items: Scholarship[]): Scholarship[] {
  return items.filter((s) => s.remind && !DONE.has(s.status));
}

/** Deadline / opening reminders that fall exactly on `today`. */
export function dueReminders(items: Scholarship[], settings: ReminderSettings, today: string): Reminder[] {
  const out: Reminder[] = [];
  for (const item of watched(items)) {
    if (item.deadline) {
      const days = daysBetween(today, item.deadline);
      if (item.date_precision === "day" && settings.days_before.includes(days)) {
        out.push({ kind: "deadline", days, item });
      } else if (item.date_precision === "month" && today.endsWith("-01") && item.deadline.slice(0, 7) === today.slice(0, 7)) {
        out.push({ kind: "expected_this_month", days, item });
      }
    }
    if (item.opens_on && item.date_precision === "day") {
      const days = daysBetween(today, item.opens_on);
      if (settings.opening_days_before.includes(days)) out.push({ kind: "opening", days, item });
    }
  }
  return out.sort((a, b) => a.days - b.days);
}

/** The weekly summary: everything closing or opening in the next `overview_days`. */
export function overview(items: Scholarship[], settings: ReminderSettings, today: string, force = false): Overview | null {
  if (!force && (!settings.weekly_overview || weekdayOf(today) !== settings.weekly_overview)) return null;
  const closing: Overview["closing"] = [];
  const opening: Overview["opening"] = [];
  for (const item of watched(items)) {
    if (item.deadline) {
      const days = daysBetween(today, item.deadline);
      if (days >= 0 && days <= settings.overview_days) closing.push({ item, days });
    }
    if (item.opens_on) {
      const days = daysBetween(today, item.opens_on);
      if (days >= 0 && days <= settings.overview_days) opening.push({ item, days });
    }
  }
  closing.sort((a, b) => a.days - b.days);
  opening.sort((a, b) => a.days - b.days);
  return closing.length || opening.length ? { closing, opening } : null;
}

function when(s: Scholarship): string {
  if (!s.deadline) return "dates not announced";
  return (s.date_precision === "month" || s.is_estimate ? "about " : "") + formatDate(s.deadline, s.date_precision);
}

function daysText(n: number): string {
  if (n === 0) return "today";
  if (n === 1) return "tomorrow";
  return `in ${n} days`;
}

function reminderLine(r: Reminder): string {
  const s = r.item;
  if (r.kind === "deadline") return `${s.name} closes ${daysText(r.days)} (${formatDate(s.deadline!)})`;
  if (r.kind === "opening") return `${s.name} opens ${daysText(r.days)} (${formatDate(s.opens_on!)})`;
  return `${s.name} is expected to close this month (${when(s)}). Check the official page for the exact date.`;
}

function facts(s: Scholarship): string {
  const parts = [s.money];
  if (s.seats) parts.push(`seats: ${s.seats.label}`);
  return parts.join("; ");
}

function subjectFor(reminders: Reminder[], ov: Overview | null): string {
  const deadlines = reminders.filter((r) => r.kind === "deadline");
  if (deadlines.length === 1 && reminders.length === 1) {
    return `${deadlines[0].item.name} closes ${daysText(deadlines[0].days)}`;
  }
  if (reminders.length) return `${reminders.length} scholarship reminders for today`;
  return `Scholarships in the next weeks: ${ov!.closing.length} closing, ${ov!.opening.length} opening`;
}

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

/** Returns null when there is nothing to send today. */
export function composeEmail(reminders: Reminder[], ov: Overview | null, siteUrl: string): Email | null {
  if (!reminders.length && !ov) return null;
  const site = siteUrl.replace(/\/$/, "");
  const link = (s: Scholarship) => (site ? `${site}/s/${s.id}` : s.official_url || "");

  const text: string[] = [];
  const html: string[] = [];
  if (reminders.length) {
    text.push("Today's reminders", "");
    html.push(`<h2 style="font-size:18px;margin:20px 0 8px">Today's reminders</h2><ul style="padding-left:18px">`);
    for (const r of reminders) {
      text.push(`- ${reminderLine(r)}`, `  ${facts(r.item)}`, `  ${link(r.item)}`, "");
      html.push(`<li style="margin-bottom:12px"><a href="${esc(link(r.item))}" style="color:#1F4E9C;font-weight:600">${esc(reminderLine(r))}</a><br><span style="color:#5B6578">${esc(facts(r.item))}</span></li>`);
    }
    html.push("</ul>");
  }
  if (ov) {
    const block = (title: string, rows: Overview["closing"], verb: string) => {
      if (!rows.length) return;
      text.push(title, "");
      html.push(`<h2 style="font-size:18px;margin:20px 0 8px">${esc(title)}</h2><table style="border-collapse:collapse;width:100%">`);
      for (const { item, days } of rows) {
        const dateText = verb === "closes" ? when(item) : formatDate(item.opens_on!, item.date_precision);
        const exact = item.date_precision === "day" && !item.is_estimate;
        const label = exact ? `${dateText} (${daysText(days)})` : dateText;
        text.push(`- ${label}: ${item.name}`, `  ${facts(item)}`, `  ${link(item)}`, "");
        html.push(`<tr><td style="padding:6px 12px 6px 0;white-space:nowrap;vertical-align:top;color:#C62E3A">${esc(label)}</td><td style="padding:6px 0"><a href="${esc(link(item))}" style="color:#14213D;font-weight:600">${esc(item.name)}</a><br><span style="color:#5B6578">${esc(facts(item))}</span></td></tr>`);
      }
      html.push("</table>");
    };
    block("Closing soon", ov.closing, "closes");
    block("Opening soon", ov.opening, "opens");
  }
  const footer = site
    ? `All scholarships: ${site} · Calendar feed: ${site}/calendar.ics`
    : "Sent by Scholarship Radar.";
  text.push(footer);
  const stripe = `<div style="height:6px;background:repeating-linear-gradient(135deg,#C62E3A 0 12px,#fff 12px 18px,#1F4E9C 18px 30px,#fff 30px 36px)"></div>`;
  return {
    subject: subjectFor(reminders, ov),
    text: text.join("\n"),
    html: `<div style="font-family:Arial,sans-serif;color:#14213D;max-width:600px;margin:auto">${stripe}<h1 style="font-size:22px;margin:16px 0 0">Scholarship Radar</h1>${html.join("")}<p style="color:#5B6578;font-size:13px;margin-top:24px">${esc(footer)}</p></div>`,
  };
}
