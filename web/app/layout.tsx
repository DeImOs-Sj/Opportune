import type { Metadata } from "next";
import { Atkinson_Hyperlegible, Bricolage_Grotesque } from "next/font/google";
import Link from "next/link";
import { data, siteUrl } from "@/lib/data";
import { formatDate } from "@/lib/dates";
import "./globals.css";

const display = Bricolage_Grotesque({ subsets: ["latin"], variable: "--font-display", display: "swap" });
const body = Atkinson_Hyperlegible({ subsets: ["latin"], weight: ["400", "700"], variable: "--font-body", display: "swap" });

const site = siteUrl();

export const metadata: Metadata = {
  title: { default: "Scholarship Radar", template: "%s · Scholarship Radar" },
  description: `${data.items.length} study-abroad scholarships with deadlines, seats and what they cover, updated every few days from official pages.`,
  ...(site ? { metadataBase: new URL(site) } : {}),
};

const REPO = process.env.NEXT_PUBLIC_REPO_URL;

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${display.variable} ${body.variable}`}>
      <body>
        <div className="stripe" aria-hidden="true" />
        <div className="wrap">
          <header className="masthead">
            <Link href="/" className="brand">Scholarship Radar</Link>
            <nav className="nav" aria-label="Main">
              <Link href="/">Scholarships</Link>
              <Link href="/universities">Universities</Link>
              <a href="/calendar.ics">Calendar feed</a>
              {REPO ? <a href={REPO}>Source code</a> : null}
            </nav>
          </header>
          {children}
          <footer className="footer">
            <p>
              Updated {formatDate(data.generated)} from {data.sources} official and listing pages. The data refreshes
              every 4 days; dates from official pages are checked against a quote from the page.
            </p>
            <p>
              Always confirm a deadline on the official page before you apply. Subscribe to{" "}
              <a href="/calendar.ics">the calendar feed</a> to see every deadline in your own calendar.
            </p>
          </footer>
        </div>
      </body>
    </html>
  );
}
