// Daily reminder email. Vercel Cron calls this (see web/vercel.json) with
// "Authorization: Bearer $CRON_SECRET"; any other caller is refused.
//
// Query options (still need the secret), handy for testing:
//   ?dry=1               show what would be sent, send nothing
//   ?weekly=1            include the weekly overview whatever the weekday
//   ?date=YYYY-MM-DD     pretend today is this date

import { timingSafeEqual } from "node:crypto";
import { data, siteUrl } from "@/lib/data";
import { todayIn } from "@/lib/dates";
import { mailConfigProblem, sendEmail } from "@/lib/mail";
import { composeEmail, dueReminders, overview } from "@/lib/reminders";

function authorized(request: Request): boolean {
  const secret = process.env.CRON_SECRET;
  if (!secret) return false;
  const given = Buffer.from(request.headers.get("authorization") ?? "");
  const expected = Buffer.from(`Bearer ${secret}`);
  return given.length === expected.length && timingSafeEqual(given, expected);
}

export async function GET(request: Request) {
  if (!process.env.CRON_SECRET) {
    return Response.json({ error: "CRON_SECRET is not set on the server" }, { status: 500 });
  }
  if (!authorized(request)) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }

  const url = new URL(request.url);
  const dateParam = url.searchParams.get("date");
  const today = dateParam && /^\d{4}-\d{2}-\d{2}$/.test(dateParam)
    ? dateParam
    : todayIn(process.env.REMINDER_TZ || "UTC");
  const reminders = dueReminders(data.items, data.reminders, today);
  const ov = overview(data.items, data.reminders, today, url.searchParams.get("weekly") === "1");
  const email = composeEmail(reminders, ov, siteUrl());

  const summary = {
    today,
    data_generated: data.generated,
    reminders: reminders.map((r) => ({ kind: r.kind, days: r.days, id: r.item.id })),
    overview: ov ? { closing: ov.closing.length, opening: ov.opening.length } : null,
  };

  if (!email) return Response.json({ ...summary, sent: false, reason: "nothing due today" });
  if (url.searchParams.get("dry") === "1") {
    return Response.json({ ...summary, sent: false, dry_run: true, subject: email.subject, text: email.text });
  }
  const problem = mailConfigProblem();
  if (problem) return Response.json({ ...summary, sent: false, error: problem }, { status: 500 });

  try {
    const via = await sendEmail(email);
    return Response.json({ ...summary, sent: true, via, subject: email.subject });
  } catch (e) {
    console.error("reminder email failed", e);
    return Response.json({ ...summary, sent: false, error: String(e) }, { status: 502 });
  }
}
