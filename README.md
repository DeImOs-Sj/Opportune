# Scholarship Radar

A self-hosted tracker for study-abroad scholarships. It keeps deadlines, seat counts and what each award covers up to date from official pages, publishes them as a website, and emails you before the deadlines you care about.

- **Website** (Next.js on Vercel). It lists every scholarship ordered by deadline, with a 120-day timeline of what's closing. Each scholarship shows how many seats it has, what it pays for, who can apply, and a quote from the official page as evidence. Visitors pick **their own countries, level and passport**. Those settings are saved in their browser only, and the list, tabs and eligibility tags adjust to them.
- **Data refresh every 4 days** (GitHub Actions). The workflow fetches about 60 sources and skips pages that haven't changed. An LLM (Gemini by default, Claude optional) extracts new or changed facts. Every extracted date must come with a verbatim quote from the page, so made-up deadlines get dropped.
- **Reminder emails** (a daily Vercel cron). You get an email 30, 14, 7, 3 and 1 days before each deadline that matches your profile, plus a weekly overview.
- **Calendar feed** at `/calendar.ics`. Subscribe to it to see every deadline in your own calendar.

It starts with 78 researched scholarships and 88 universities across 25 countries, from fully funded awards (Chevening, Gates Cambridge, Knight-Hennessy, MEXT, Erasmus Mundus and more) down to partial tuition waivers.

> Always confirm a deadline on the official page before you apply. Dates marked "about" are estimates from previous years.

## How it works

```text
every 4 days, GitHub Actions
  seeds/*.yaml ─┐
  sources.yaml ─┴→ fetch (robots.txt, 2 s per domain) → page changed? ─ no → skip
                                                         └ yes → LLM extracts JSON
                                                                 (dates need a verbatim quote)
               → merge (official pages beat listing sites; conflicts are flagged)
               → roll past deadlines forward a year as estimates
               → commit data/radar.db, web/data/radar.json, web/public/calendar.ics
                    │
                    └→ Vercel rebuilds the website from radar.json

every day, Vercel Cron → /api/cron/remind → email for deadlines 30/14/7/3/1 days away
```

| Folder | What's in it |
|---|---|
| `radar/` | The Python pipeline: fetch, extract, merge, score, export |
| `seeds/` | Researched starting data: `scholarships.yaml`, `seats.yaml`, `universities.yaml`, `sources.yaml`, `profile.yaml` |
| `web/` | The Next.js website and the reminder cron (`web/app/api/cron/remind`) |
| `data/radar.db` | SQLite state, committed by the workflow. It stores page hashes, not page text. |
| `.github/workflows/` | `refresh.yml` (every 4 days) and `ci.yml` (tests on every push) |

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and Node.js 22.18 or newer.

```bash
git clone https://github.com/<you>/scholarship-radar && cd scholarship-radar
uv sync --python 3.12

# Build the website data from the seed data. No API key needed.
uv run radar run --no-fetch

# Start the website
cd web && npm install && npm run dev     # http://localhost:3000
```

To fetch live data, get a free Gemini key at <https://aistudio.google.com/apikey> and run:

```bash
cp .env.example .env        # then fill in GEMINI_API_KEY
set -a; . ./.env; set +a
uv run radar run            # fetch → extract → web/data/radar.json
```

## Deploy your own

1. **Fork this repository.** On your fork, open the **Actions** tab and enable workflows, because scheduled workflows are off in forks by default.
2. **Add secrets.** Go to Settings → Secrets and variables → Actions:
   - Secret `GEMINI_API_KEY` (or `ANTHROPIC_API_KEY`).
   - Optional secret `RADAR_PROFILE_YAML`: your private profile as YAML text. Use a secret rather than a variable, because Actions logs are public on public repos and only secrets are masked (see [Your profile](#your-profile)).
   - Optional variable `SITE_URL`: your site's address, used for links in the digest.
3. **Import the repo on Vercel.** On <https://vercel.com/new>, set the **Root Directory** to `web`. The framework is detected as Next.js. Every commit, including the refresh workflow's data commits, redeploys the site.
4. **Set up reminder emails.** In Vercel → Project → Settings → Environment Variables, add the values listed in [`web/.env.example`](web/.env.example):
   - `CRON_SECRET`: a random string, for example from `openssl rand -hex 32`.
   - `REMINDER_TO`: your email address.
   - `REMINDER_TZ`: your time zone, for example `Asia/Kolkata`.
   - For Gmail: `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=465`, `SMTP_USER` (your address) and `SMTP_PASSWORD`. Use an [app password](https://myaccount.google.com/apppasswords), not your normal password. Creating one requires 2-step verification.
   - Or use [Resend](https://resend.com): set `RESEND_API_KEY` and `REMINDER_FROM` instead.
   - Then redeploy. The cron in [`web/vercel.json`](web/vercel.json) runs once a day at 03:30 UTC.
5. **Run the first refresh.** Go to Actions → Refresh data → Run workflow.

To test the reminders without sending anything, call the route with your secret:

```bash
curl -H "Authorization: Bearer $CRON_SECRET" "https://<your-site>/api/cron/remind?dry=1&weekly=1"
# ?date=2026-12-01 pretends it's another day; drop dry=1 to send a real email
```

## Your profile

The website doesn't use a profile: each visitor sets their own countries, level and passport in the browser. The profile only controls **your** reminder emails and the optional digest: which levels, which nationality, and which countries rank first.

Settings are layered so that nothing personal ends up in the public repository:

1. `seeds/profile.yaml` holds the shared, neutral defaults. It's committed, so keep it generic.
2. `profile.local.yaml` in the project root holds your private overrides. It's git-ignored. See [`profile.local.example.yaml`](profile.local.example.yaml).
3. The `RADAR_PROFILE_YAML` environment variable holds the same YAML text. Use it on GitHub Actions, where there's no local file.

```yaml
nationality: IN
levels: [master, phd]
priority_countries: {NL: 20, GB: 15, SG: 15}
reminders:
  days_before: [30, 14, 7, 3, 1]
  weekly_overview: monday
```

## Commands

```bash
uv run radar run [--send] [--no-fetch]   # the full pipeline (what the workflow runs)
uv run radar fetch [--all] [-s SOURCE]   # fetch due pages, detect changes
uv run radar extract [-s SOURCE]         # LLM extraction on changed pages
uv run radar digest [--send]             # rebuild outputs and the digest
uv run radar list [-c NL] [-f full]      # quick terminal view
uv run radar check-sources               # check that every source URL responds
uv run pytest                            # pipeline tests
cd web && npm test && npm run lint       # website tests (reminder logic) and lint
```

## Adding data

- **A scholarship:** add an entry to `seeds/scholarships.yaml`. The format is explained at the top of the file.
- **Seat counts:** add them to `seeds/seats.yaml` with a `source` link. Mark numbers that only listing sites quote with `unofficial: true`. When an official page states a number, the scraper replaces the seed value and keeps the page's sentence as evidence.
- **A source page:** add it to `seeds/sources.yaml`. Use `kind: official` for the provider's own page and `aggregator` for listing sites. Run `uv run radar check-sources` to test it.

Some sites refuse automated requests. Those are listed with `enabled: false` and a reason, rather than worked around.

## Privacy and secrets

- No secrets are stored in the repository. API keys and email settings live in GitHub secrets, Vercel environment variables, or your git-ignored `.env`. Both `.env.example` files list every variable without values.
- Visitor settings (countries, level, passport) stay in the visitor's browser (`localStorage`). The site has no accounts, cookies or analytics.
- The committed database keeps page hashes and extracted facts, not copies of the pages. Page text is deleted once a page has been processed.
- The reminder route only runs with the `CRON_SECRET` bearer token, so nobody else can trigger emails.

## Contributing

Corrections to scholarship data are the most useful contribution. Please link the official page in your pull request. For code changes, run `uv run pytest` and `cd web && npm test && npm run lint && npm run build` before opening a PR. CI runs the same checks.

[DESIGN.md](DESIGN.md) has the original research notes and design decisions.

## License

[MIT](LICENSE)
