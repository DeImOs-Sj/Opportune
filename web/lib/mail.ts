// Sends an email with SMTP (e.g. Gmail with an app password) or the Resend API.
// Everything comes from environment variables; see web/.env.example.

import nodemailer from "nodemailer";
import type { Email } from "./reminders";

export function mailConfigProblem(): string | null {
  if (!process.env.REMINDER_TO) return "REMINDER_TO is not set";
  if (process.env.RESEND_API_KEY) return process.env.REMINDER_FROM ? null : "REMINDER_FROM is required with RESEND_API_KEY";
  const missing = ["SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"].filter((k) => !process.env[k]);
  return missing.length ? `Set ${missing.join(", ")} (or RESEND_API_KEY) to send email` : null;
}

export async function sendEmail(email: Email): Promise<string> {
  const to = process.env.REMINDER_TO!.split(",").map((s) => s.trim()).filter(Boolean);

  if (process.env.RESEND_API_KEY) {
    const res = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${process.env.RESEND_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify({ from: process.env.REMINDER_FROM, to, subject: email.subject, text: email.text, html: email.html }),
    });
    if (!res.ok) throw new Error(`Resend refused the email: HTTP ${res.status} ${await res.text()}`);
    return "resend";
  }

  const port = Number(process.env.SMTP_PORT || 465);
  const transport = nodemailer.createTransport({
    host: process.env.SMTP_HOST,
    port,
    secure: port === 465,
    auth: { user: process.env.SMTP_USER, pass: process.env.SMTP_PASSWORD },
  });
  await transport.sendMail({
    from: process.env.REMINDER_FROM || `Scholarship Radar <${process.env.SMTP_USER}>`,
    to,
    subject: email.subject,
    text: email.text,
    html: email.html,
  });
  return "smtp";
}
