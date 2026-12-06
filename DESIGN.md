# Scholarship Radar: Design

> **Note (Dec 2026):** this is the original design document. Since then the static dashboard was replaced by a Next.js site in `web/` (deployed on Vercel), the data refreshes every 4 days instead of daily, reminder emails are sent by a Vercel cron, and seat counts were added (`seeds/seats.yaml`). The README describes the current setup.

A personal tool that keeps three things up to date, by country:
1. **Top universities**, with their intake and application dates.
2. **Scholarships** from universities, governments and NGOs: fully funded ones first, **partial funding too**, ranked by how much of the cost they cover.
3. **What changed**: a scrape runs every day and you get a digest at the end of the day.

**Scope: global.** Any fully funded opportunity, in any country, is in scope.

**Priority countries** (tracked more deeply and ranked first, but not the only ones):
🇳🇱 Netherlands (first choice), 🇺🇸 USA, 🇬🇧 UK, 🇸🇬 Singapore, 🇯🇵 Japan, 🇲🇾 Malaysia, 🇦🇪 UAE (Dubai / Abu Dhabi).

| | Priority countries | Rest of the world |
|---|---|---|
| Universities | Hand-curated list, scholarships page of each one scraped | Top-N per country taken from the yearly rankings |
| Scholarships | University-level + government schemes, official pages scraped daily | Big government / foundation schemes + everything the aggregators surface |
| Ranking in digest | Boosted to the top of each section | Included, ordered by relevance score |
| Priority list | Lives in `profile.yaml` and can be changed any time | — |

---

## 1. Core principles (learned from the research)

| Principle | Why |
|---|---|
| **Official pages are the truth. Aggregators are only for discovery.** | Utrecht's official page says the Utrecht Excellence Scholarship *"will no longer be offered for programmes starting in 2026–2027"*, yet aggregator sites and Instagram still advertise "Utrecht Excellence 2027". Every record keeps a `source_tier` and a `last_verified_official` date. |
| **Predict dates before they're announced.** | Most schemes repeat on the same yearly cycle. Example: MIS (Malaysia) ran 4 Mar – 3 Apr 2026, and the portal now just says "closed". The app shows "Expected: ~Mar 2027 (based on 2026)" and marks it as an estimate until the official page confirms. This is how you get dates *in advance*. |
| **Run the LLM only when a page changes.** | Fetch → normalize → hash. Extraction runs only if the hash changed, so most days cost close to nothing. |
| **Every extracted date needs a verbatim quote.** | The extractor must return the exact sentence the deadline came from. No quote means the date is rejected, which stops hallucinated deadlines. |
| **Global coverage, priority ranking.** | Nothing is filtered out by country. Instead each opportunity gets a `relevance_score` (see §4), and priority countries get a boost. A fully funded scholarship in Korea still shows up; a Dutch one just appears above it. |
| **Every funding level is in scope, labelled honestly.** | `funding_type` is one of: `full` (tuition + living stipend), `full_tuition` (tuition only), `partial`, `salaried` (Dutch PhDs are paid jobs, which is effectively fully funded), or `loan` (some NGO "scholarships" are really interest-free loans or part loan). Fully funded awards come first. Partial awards are included and ranked by `est_coverage_pct` (how much of the real cost they cover). `loan` is never shown as a scholarship. |
| **Partial awards can be stacked.** | Two partial awards together can add up to full funding (e.g. NL Scholarship €5,000 + a university tuition waiver). Each award has a `stackable` flag, and the dashboard shows possible combinations for the same university. |
| **Show the strings attached.** | Some awards come with obligations: Singapore's MOE Tuition Grant requires 3 years of work in Singapore, Chevening requires 2 years back home, Fulbright (J-1 visa) has a 2-year home-residency rule. These go in `strings_attached` and are shown next to the award. |
| **Conflicting sources are flagged, not guessed.** | Example: some sites say the Orange Tulip Scholarship ended in 2024, others list 1 Apr 2027 deadlines. When sources disagree and no official page settles it, the record is marked `disputed` and shown with a warning. |

---

## 2. Architecture

```
            ┌──────────── daily (cron / systemd timer / GitHub Actions) ────────────┐
            │                                                                        │
 sources.yaml ──► Fetcher ──► Normalizer ──► Change detector ──► Extractor ──► Reconciler ──► SQLite
 (URLs + tier     httpx /      html→clean     sha256 vs last      CSS adapter     merge, dedupe,     │
  + adapter)      Playwright   text           snapshot            or LLM (JSON)   official wins      │
                  (polite,                    unchanged → skip                    → events log       │
                   cached)                                                                            ▼
                                                                         Reporter (end of day)
                                                                         ├─ Digest → Telegram / email
                                                                         ├─ calendar.ics (subscribe on phone)
                                                                         └─ web/data/radar.json → Next.js site on Vercel
```

### Components

| Component | Choice | Notes |
|---|---|---|
| Language | **Python 3.12** via `uv` | You already have `uv`. The system Python is 3.10, so `uv` manages its own. |
| HTTP | `httpx` + `selectolax` | Fast. Most official university pages are static HTML. |
| JS-heavy pages | `playwright` (only for sources marked `js: true`) | Some portals (e.g. Studyportals, some UAE sites) need it. |
| Extraction | 1) a **CSS-selector adapter** for stable pages, 2) **LLM extraction** for everything else | The LLM returns strict JSON matching the schema below. Gemini (`gemini-3.8-flash`) by default; Claude optional. |
| Storage | **SQLite** (`radar.db`) | One file, easy to back up. Can move to Postgres later if it becomes a public app. |
| Scheduler | cron / systemd timer / GitHub Actions | See §6. |
| Notifications | Telegram bot (easiest) or Gmail SMTP | Digest sent once a day. |
| CLI | `typer` | `radar fetch`, `radar extract`, `radar digest`, `radar run` (all steps). |

### Politeness / robustness
- Respect `robots.txt`. At most 1 request every 2 seconds per domain. Generic User-Agent.
- Retry with backoff. If a source fails, log it and move on; one bad site never stops the run.
- If a source fails 3 days in a row, it shows up in the digest under "⚠️ broken sources" (the page probably moved).
- Keep the last N snapshots per source so you can diff "what exactly changed on this page".

---

## 3. Data model (SQLite)

```sql
universities(
  id, name, country, city,
  tier,                                  -- priority | global  (from profile.priority_countries)
  rank_qs, rank_the, rank_year,          -- refreshed yearly, not daily
  website, admissions_url, scholarships_url,
  notes
)

intakes(                                  -- "when can I apply"
  id, university_id, level,               -- bachelor | master | phd
  term,                                   -- e.g. "Sep 2027", "Apr 2027"
  app_opens, app_deadline,
  is_estimate BOOLEAN, estimate_basis,    -- "same as 2026 cycle"
  source_id, evidence_quote, last_verified
)

scholarships(
  id, name, provider,                     -- "TU Delft", "Govt of Japan (MEXT)"
  university_id NULL,                     -- NULL = government / NGO / multi-university
  provider_type,                          -- university | government | ngo_foundation | multilateral | corporate
  host_countries,                         -- JSON list, e.g. ["NL"], ["EU"] for Erasmus Mundus, ["ANY"] for portable NGO awards
  levels,                                 -- JSON list
  funding_type,                           -- full | full_tuition | partial | salaried | loan
  covers,                                 -- JSON: {tuition, stipend, flights, insurance, housing}
  stipend_amount, stipend_currency,
  award_amount, award_currency, award_period, -- e.g. 5000 EUR one_time | 10000 GBP per_year | 50% tuition
  award_eur,                              -- normalized to EUR for comparison
  est_coverage_pct,                       -- 0–100: award / estimated cost of attendance (seeds/costs.yaml)
  stackable BOOLEAN NULL,                 -- can be combined with other awards (NULL = unknown)
  strings_attached,                       -- e.g. "3-yr Singapore work bond", "return home 2 yrs"
  eligible_nationalities,                 -- JSON: ["ALL"] or ["IN","PK",...] or ["ASEAN"]
  opens_on, deadline, deadline_tz,
  is_estimate BOOLEAN, estimate_basis,
  status,                                 -- upcoming | open | closing_soon | closed | discontinued | disputed
  relevance_score,                        -- recomputed daily, see §4 step 7
  official_url, source_tier,              -- official | aggregator
  evidence_quote, last_verified_official,
  first_seen, updated_at
)

sources(
  id, url, kind,                          -- official | aggregator | ranking
  adapter,                                -- "css:tudelft" | "llm"
  js BOOLEAN, country, entity_ref,
  last_hash, last_fetched, fail_streak
)

snapshots(id, source_id, fetched_at, hash, text)       -- keep last 10 per source
events(id, at, kind, entity, entity_id, before, after)  -- new | deadline_changed | opened | closed | discontinued
profile(key, value)                                    -- nationality, level, fields, priority_countries → eligibility + ranking
```

---

## 4. Daily pipeline

1. **Fetch** every source due today. Official pages for priority countries and global schemes run daily; aggregators run daily; rankings run yearly. Official pages for other countries' universities run weekly to keep the run short.
2. **Normalize**: strip nav, footer and cookie banners, collapse whitespace, then compute `sha256`.
3. **Skip** sources whose hash is unchanged (expected for about 90% of pages on most days).
4. **Extract** from changed pages, producing structured JSON:
   ```json
   {"scholarships":[{"name":"...","funding_type":"full","levels":["master"],
     "deadline":"2026-12-01","deadline_tz":"CET","opens_on":null,
     "eligible_nationalities":["ALL"],"covers":{"tuition":true,"stipend":true},
     "evidence_quote":"The deadline is 1 December 2026 at 23:59 CET."}]}
   ```
   Then validate: the date must parse, and `evidence_quote` must appear verbatim in the page text.
5. **Reconcile**: match against existing records by fuzzy name + provider. Official sources overwrite aggregator data. Every difference is written to `events`.
6. **Predict**: for schemes with no current-cycle date, project last cycle's dates forward one year and set `is_estimate = true`.
7. **Status + score**: recompute `open`, `closing_soon` (≤14 days), `closed`, `upcoming`. Then compute `relevance_score`:
   ```
   score = funding    (full / salaried = 40; otherwise by coverage:
                       ≥75% = 30, 50–75% = 22, 25–50% = 14, <25% = 6)
         + eligible   (you're eligible = 25, unknown = 10, not eligible = hidden)
         + level/field match (up to 15)
         + priority country boost (+15; Netherlands +20)
         + urgency    (closing ≤14 days +10, opening ≤30 days +5)
         + trust      (verified on official page +5)
   ```
   The weights live in `profile.yaml` so you can tune them.
8. **Report** (end of day). Every section is global, sorted by score, so priority countries naturally come first:
   - 🔥 Closing in ≤14 days (eligible for you)
   - 🆕 New opportunities found today, in two groups: **💰 Fully funded** and **🪙 Partial** (partial awards covering under 25% go only to the dashboard, to keep the digest short; the threshold is set in `profile.yaml`)
   - 🧩 New stacking combos (two or more partial awards at the same university that add up to ≥75% coverage)
   - ✏️ Deadlines changed / opened / closed / discontinued
   - 📅 Opening in the next 30 days (including predicted ones)
   - 🌍 "Wildcards": the top 3 high-scoring opportunities outside priority countries, so good global finds never get buried
   - ⚠️ Broken sources
   - Plus a regenerated `calendar.ics` and `web/data/radar.json` (the website data)

---

## 5. Seed data (v1)

### 5a. Universities (refreshed yearly from QS/THE)

**Priority countries: hand-curated, scraped deeply**

| Country | Universities |
|---|---|
| 🇳🇱 Netherlands | TU Delft, University of Amsterdam, Utrecht, Leiden, Erasmus Rotterdam, Groningen, Wageningen, TU Eindhoven, Twente, Radboud, Maastricht, VU Amsterdam, Tilburg |
| 🇸🇬 Singapore | NUS, NTU, SMU, SUTD |
| 🇯🇵 Japan | UTokyo, Kyoto, Osaka, Tohoku, Institute of Science Tokyo, Nagoya, Kyushu, Hokkaido, Keio, Waseda |
| 🇲🇾 Malaysia | Universiti Malaya, UKM, UPM, USM, UTM, UTP (Petronas), Taylor's, UCSI, Monash Malaysia, Nottingham Malaysia |
| 🇦🇪 UAE | Khalifa University, MBZUAI, NYU Abu Dhabi, UAE University, American University of Sharjah, University of Sharjah, AUD (Dubai) |
| 🇺🇸 USA | MIT, Stanford, Harvard, Caltech, Princeton, Yale, UChicago, Columbia, UPenn, Johns Hopkins, Cornell, UC Berkeley, Carnegie Mellon, Michigan, UCLA, Amherst, Dartmouth, Bowdoin |
| 🇬🇧 UK | Oxford, Cambridge, Imperial, UCL, LSE, Edinburgh, King's College London, Manchester, Bristol, Warwick, Glasgow, Durham, St Andrews |

> Note on the USA: **funding depends heavily on level.**
> - **PhD:** almost always fully funded (tuition waiver + stipend through research or teaching assistantships). This is the strongest US route.
> - **Undergraduate:** a handful of universities are need-blind for international students and meet 100% of demonstrated need (e.g. Harvard, Yale, Princeton, MIT, Amherst, Dartmouth, Bowdoin). These policies change, so the scraper checks each financial-aid page.
> - **Master's:** rarely funded. Mostly external scholarships (Fulbright, Knight-Hennessy, etc.).
>
> Note on the UK: Master's funding comes mainly from big named schemes (Chevening, Commonwealth, Gates, Clarendon, Rhodes). PhD funding comes from university studentships and UKRI studentships, which are now open to international students (with a cap on how many go to them).

> Note: Dubai itself has few fully funded options. The fully funded UAE programmes are mostly in **Abu Dhabi** (Khalifa, MBZUAI, NYUAD, UAEU).

**Rest of the world: generated from rankings**
- Top ~15 per country from QS/THE for every country with at least one university in the global top 500, imported once a year into `seeds/universities.yaml` with `tier: global`.
- Their scholarship pages are checked **weekly**. Universities that are known to fund generously (e.g. KAUST, ETH Zurich, HKU / HKUST / CUHK, KAIST, Toronto) are promoted to daily checks.

### 5b. Priority countries: fully funded scholarships (research, 27 Nov 2026; to be verified by the scraper)

| Country | Scheme | Level | Funding | Deadline / cycle | Notes |
|---|---|---|---|---|---|
| 🇳🇱 | **TU Delft Justus & Louise van Effen** | MSc | Full tuition + living | **1 Dec 2026, 23:59 CET** | 16 full awards. Results by end of Mar 2027. |
| 🇳🇱 | **TU/e Eindhoven Talent Scholarship** | MSc | Generous / near-full | **1 Jan 2027, 23:59 CET** | For Sep 2027 start. |
| 🇳🇱 | **Amsterdam Merit Scholarship (UvA)** | MSc | Partial to full | ~15 Jan – 15 Feb 2027 (varies by faculty) | Non-EU only. |
| 🇳🇱 | Leiden Excellence Scholarship (LExS) | MSc | Mostly partial | ~1 Feb 2027 | Some full awards exist (e.g. CEU track, 1 Feb 2027). |
| 🇳🇱 | ~~Utrecht Excellence Scholarship~~ | — | — | **Discontinued** | Official uu.nl confirms. Aggregators are stale. |
| 🇳🇱 | **Dutch PhD positions** | PhD | **Salaried** (employee contract) | Rolling | Source: academictransfer.com. Effectively fully funded. |
| 🇪🇺 | **Erasmus Mundus Joint Masters** | MSc | Full | Mostly Oct – Jan each year | Many include a semester in NL. Source: EACEA catalogue. |
| 🇸🇬 | **SINGA (A*STAR)** | PhD | Full + stipend + airfare | **1 Dec 2026** (Aug 2027 intake); also 1 Jun | Bond-free. |
| 🇸🇬 | NUS / NTU Research Scholarships | PhD | Full + stipend | Per department (~Nov – Jan) | |
| 🇸🇬 | ASEAN Undergraduate Scholarship | UG | Full tuition + allowance | ~Jan – Mar | **ASEAN nationals only.** |
| 🇯🇵 | **MEXT (Embassy route)** | UG / MSc / PhD | Full + monthly stipend + airfare | ~Apr – Jun (varies by country) | Your country's Japanese embassy page is the official source. |
| 🇯🇵 | MEXT (University recommendation) | MSc / PhD | Full | Per university (e.g. UTokyo ~Oct) | |
| 🇯🇵 | ADB-JSP, JDS | MSc | Full | Varies | Only certain nationalities. |
| 🇲🇾 | **Malaysia International Scholarship (MIS)** | MSc / PhD | Full + MYR stipend | Last cycle: 4 Mar – 3 Apr 2026 → **predict ~Mar 2027** | biasiswa.mohe.gov.my |
| 🇲🇾 | UM / UTM / UPM Graduate Research Assistantships | MSc / PhD | Tuition waiver + stipend | Rolling | |
| 🇦🇪 | **MBZUAI** | MSc / PhD (AI) | Full + stipend + housing | Rolling (~Dec – Mar main round) | |
| 🇦🇪 | **Khalifa University** | BSc / MSc / PhD | Full + stipend | Per intake | No separate scholarship form; you're considered when you apply for admission. |
| 🇦🇪 | NYU Abu Dhabi | UG | Need-based, can cover the full cost | Early / Regular Decision (Nov / Jan) | |
| 🇦🇪 | UAEU Graduate Assistantships | MSc / PhD | Tuition + stipend | Per intake | |
| 🇬🇧 | **Chevening** | MSc | Full | Aug – early Nov (typical) | Chevening-eligible countries. Requires 2 years' work experience. |
| 🇬🇧 | **Commonwealth Masters / PhD** | MSc / PhD | Full | Sep – Nov (typical) | Commonwealth low/middle-income countries. |
| 🇬🇧 | **Gates Cambridge** | MSc / PhD | Full | Confirmed: 14 Oct, 8 Dec 2026, 6 Jan 2027 | Non-UK. Apply through the Cambridge course application. |
| 🇬🇧 | **Clarendon (Oxford)** | MSc / PhD | Full | With course application, Dec / Jan (typical) | No separate application needed. |
| 🇬🇧 | **Rhodes (Oxford)** | MSc / PhD | Full | Jun – Oct (typical) | Country-specific constituencies. |
| 🇬🇧 | Reach Oxford; Edinburgh / Imperial / UCL PhD scholarships | UG / PhD | Full | Per university | Reach Oxford is for low-income countries. |
| 🇬🇧 | UKRI + university PhD studentships | PhD | Full + stipend | Rolling, peak Nov – Feb | Sources: findaphd.com, jobs.ac.uk. |
| 🇺🇸 | **Funded PhDs (RA / TA)** | PhD | **Salaried** (tuition waiver + stipend) | Application deadlines mostly 1 Dec – 15 Jan | Tracked per university and department. |
| 🇺🇸 | **Need-based full aid (need-blind for internationals)** | UG | Up to the full cost of attendance | Early (Nov 1) / Regular (~Jan 1) | Harvard, Yale, Princeton, MIT, Amherst, Dartmouth, Bowdoin. Verify each year. |
| 🇺🇸 | **Knight-Hennessy (Stanford)** | MSc / PhD / professional | Full | ~Oct (typical) | All nationalities. |
| 🇺🇸 | **Fulbright Foreign Student Program** | MSc / PhD | Full | Varies by country (~Feb – Oct) | Run by the US embassy / Fulbright commission in your country. |

### 5c. Global fully funded schemes (always tracked, any country)

The windows below are **typical yearly cycles**, not confirmed 2027 dates. The scraper confirms each one on the official page; until then it is shown as an estimate.

| Host | Scheme | Level | Typical window | Eligibility notes |
|---|---|---|---|---|
| 🇪🇺 Europe | **Erasmus Mundus Joint Masters** | MSc | Oct – Jan | All nationalities. Study in 2–3 European countries. |
| 🇩🇪 Germany | **DAAD** (many programmes) | MSc / PhD | Varies (e.g. STEM study scholarship: 31 Aug 2026) | Varies by programme. Plus most German public universities charge no tuition. |
| 🇸🇪 Sweden | Swedish Institute (SI) Global Professionals | MSc | Programme application by 15 Jan 2027, then SI round ~Feb | Listed countries only. |
| 🇨🇭 Switzerland | Swiss Government Excellence; ETH Excellence Masters | MSc / PhD | Swiss Govt ~Sep – Dec (by country); ETH ~Nov – Dec | |
| 🇫🇷 France | Eiffel Excellence | MSc / PhD | ~Oct – Jan (the university nominates you) | Non-French. |
| 🇭🇺 Hungary | Stipendium Hungaricum | UG / MSc / PhD | ~Nov – mid Jan | Partner countries. |
| 🇹🇷 Türkiye | Türkiye Burslari | UG / MSc / PhD | ~Jan – Feb | All nationalities. |
| 🇰🇷 Korea | Global Korea Scholarship (GKS) | UG / MSc / PhD | Grad ~Feb – Mar; UG ~Sep – Oct | Partner countries. |
| 🇨🇳 China | CSC Chinese Government Scholarship; Schwarzman (Tsinghua) | MSc / PhD | CSC ~Dec – Apr; Schwarzman ~Sep | |
| 🇭🇰 Hong Kong | Hong Kong PhD Fellowship (HKPFS) | PhD | ~Sep – 1 Dec | All nationalities. |
| 🇸🇦 Saudi Arabia | KAUST Fellowship | MSc / PhD | Rounds ~Dec – Jan | All nationalities. Full + stipend + housing. |
| 🇨🇦 Canada | University-funded PhDs; Lester B. Pearson (Toronto, UG) | UG / PhD | Pearson ~Nov – Jan; PhD by department | |
| 🇦🇺 Australia | Australia Awards; university RTP scholarships | MSc / PhD | Australia Awards ~Feb – Apr; RTP by university | Australia Awards: listed countries only. |

### 5d. NGO, foundation and multilateral scholarships

These are funded by charities, trusts, foundations and development banks rather than by a university or government. Two things make them different, and the data model handles both:
- **Many are portable.** You win the award first and then use it at a university you choose (`host_countries: ["ANY"]`). So they're matched against *all* your target universities, including priority countries.
- **Some are really loans.** These are marked `funding_type: loan` and kept out of the scholarship lists.

Windows are typical yearly cycles unless marked confirmed. Everything is re-verified by the scraper.

| Organization | Type | Level | Funding | Window | Eligibility / notes |
|---|---|---|---|---|---|
| **Rotary Foundation: Peace Fellowships** | NGO | MSc / certificate | Full | 2027-28 round closed. **2028-29 opens ~Feb 2027**, closes ~15 May | All nationalities. Needs peace/development work experience. Study at Rotary Peace Centres (incl. Duke-UNC, Bradford UK, Uppsala, ICU Tokyo, Chulalongkorn). |
| **Rotary Foundation: Global Grant Scholarships** | NGO | MSc / PhD | Typically US$30k+ (often close to full) | Set by your local Rotary club/district, usually 6–12 months before the course starts | Apply through the Rotary club where you live. Cause-related fields (health, education, environment, peace, etc.). |
| **Joint Japan / World Bank Graduate Scholarship (JJ/WBGSP)** | Multilateral | MSc | Full | ~Feb – May (typical) | Developing countries, with development work experience. Specific partner Master's programmes (several in the USA, UK, Japan, NL). |
| **OPEC Fund Scholarship Award** | Multilateral | MSc | Full (tuition + living + travel) | Yearly (check page) | Developing countries (non-OPEC members). |
| **Islamic Development Bank (IsDB) Scholarships** | Multilateral | UG / MSc / PhD | Full | Yearly | IsDB member countries + Muslim communities in non-member countries. |
| **Mastercard Foundation Scholars Program** | Foundation | UG / MSc | Full | Per partner university (e.g. Sciences Po, Univ. of Rwanda, Toronto, Edinburgh) | African nationals. |
| **Aga Khan Foundation International Scholarship** | Foundation | MSc / PhD | ⚠️ **50% grant / 50% loan** | ~Jan – Mar | Selected developing countries. Marked `loan` (part loan). |
| **German political foundations**: Heinrich Böll, Konrad Adenauer (KAS), Friedrich Ebert (FES), Rosa Luxemburg, Friedrich Naumann | Foundation | MSc / PhD in Germany | Full monthly stipend (German tuition is mostly free) | Böll confirmed: **15 Jan – 1 Mar 2027** (Spring round), **15 Jul – 1 Sep 2027** (Fall round). Others vary | International students at German universities. Selection weighs values and civic engagement alongside grades. |
| **AAUW International Fellowships** | NGO | MSc / PhD in USA | US$20k – 50k | ~Aug – mid Nov (typical) | Women, non-US citizens. Course must start by 15 Sep 2027 for the current cycle. |
| **P.E.O. International Peace Scholarship** | NGO | MSc / PhD in USA / Canada | Up to US$12,500/yr (partial) | Yearly | Women from outside the USA/Canada. Need-based. |
| **Wellcome Trust PhD programmes** | Foundation | PhD in UK | Full + stipend | Per programme, ~Nov – Jan | Health / biomedical science. All nationalities. |
| **Inlaks Shivdasani Foundation** | Foundation | MSc / PhD (USA, UK, Europe) | Up to US$100k | Main round closed for 2027. KCL PhD track: **mid-Feb – 31 Mar 2027** (confirmed) | Indian nationals only. |
| **Felix Scholarships** | Trust | MSc / PhD at Oxford, Reading, SOAS | Full | ~Oct – Jan (per university) | India and other developing countries. Financial need. |
| **Charles Wallace India Trust** | Trust | Short courses / MSc in UK | Partial | Yearly | Indian nationals, arts and heritage fields. |
| **J.N. Tata Endowment, K.C. Mahindra, Narotam Sekhsaria** | Foundation | MSc / PhD abroad | ⚠️ **Loan scholarships** (interest-free) | ~Jan – Mar | Indian nationals. Marked `loan`. |
| **Al Ghurair Foundation** | Foundation | UG / MSc | Full | Yearly | Arab nationals / UAE residents (relevant to the UAE priority). |
| **Corporate PhD fellowships**: Google, Microsoft Research, Meta, Apple Scholars in AI/ML | Corporate | PhD | Stipend + tuition | Mostly Apr – Oct; usually needs a university nomination | Usually for students already enrolled in a PhD. Tracked for later. |

> Some well-known programmes have **ended** (e.g. Ford Foundation International Fellowships, Open Society's Civil Society Leadership Awards, Schlumberger's Faculty for the Future). Aggregators still list them, which is exactly why the "official page wins" rule exists. The reconciler marks them `discontinued` once the official page confirms it.

### 5e. Partial funding opportunities

Partial awards are far more numerous than full ones, and they're often easier to win. So the scraper treats them as first-class records. Amounts are what the research found; the scraper verifies every one. Coverage is calculated against `seeds/costs.yaml`.

| Country | Scheme | Level | Amount | Window | Notes |
|---|---|---|---|---|---|
| 🇳🇱 | **NL Scholarship** (formerly Holland Scholarship) | BSc / MSc | **€5,000 one-time**, first year | **Open now** for 2027-28. Deadline set by each university: **1 Feb 2027** (research universities, e.g. VU, Groningen) or 1 May 2027 | Non-EEA students. Stackable with some university awards. |
| 🇳🇱 | Leiden Excellence (LExS), Amsterdam Merit, Radboud Scholarship, Erasmus Holland-Excellence, Tilburg Excellence, VU Fellowship, Twente Scholarship (UTS), Wageningen Anne van den Ban | MSc | Tuition reduction (often €5k–€15k+) up to near-full | ~1 Dec 2026 – 1 Feb 2027 | ⚠️ Dutch budget cuts (Utrecht already dropped its scheme), so the scraper checks each one for `discontinued` every cycle. |
| 🇳🇱 | Orange Tulip Scholarship | MSc | Partial to full tuition | ~1 Apr 2027 (if it still runs) | ⚠️ **`disputed`**: some sources say it ended in 2024, others list 2027 deadlines at Fontys, Hanze, IHS, ISS, Wittenborg. |
| 🇬🇧 | **GREAT Scholarships** (British Council + UK universities) | MSc (1-year) | **£10,000** towards tuition | Per university, ~Jan – May | 140+ awards from 60+ universities. Only for listed countries (e.g. India, Malaysia, Indonesia, Pakistan, Bangladesh, Egypt, Nigeria, Mexico, Vietnam). |
| 🇬🇧 | University international / Vice-Chancellor's scholarships (Edinburgh, Manchester, Bristol, Warwick, Glasgow, etc.) | BSc / MSc | £2k – £10k, sometimes 50% tuition | Per university | Usually automatic consideration or a short form. |
| 🇺🇸 | University merit scholarships for international students | BSc / MSc | 10% – 100% tuition | With admission (Nov – Feb) | Strong at many mid-ranked US universities. Rare at top-ranked ones, which give need-based aid instead. |
| 🇺🇸 | Departmental assistantships for Master's students | MSc | Partial tuition waiver + small stipend | After admission | Not guaranteed. Worth asking each department. |
| 🇸🇬 | **MOE Tuition Grant** | BSc / MSc | Large tuition subsidy (often well over half the fee) | With admission | ⚠️ **Requires 3 years of work in Singapore** after graduating (`strings_attached`). |
| 🇸🇬 | NUS / NTU / SMU coursework Master's scholarships | MSc | Partial tuition | Per programme | |
| 🇯🇵 | **JASSO Honors Scholarship** | UG / MSc / PhD | ~¥48,000 / month | Via your university, after arrival or with admission | Self-funded international students. |
| 🇯🇵 | University tuition waivers (30% / 50% / 100%) | All | Up to full tuition | Per semester | Common at national universities (UTokyo, Kyoto, Tohoku, etc.). |
| 🇲🇾 | Private university merit scholarships (Taylor's, UCSI, Monash Malaysia, Nottingham Malaysia, Sunway) | BSc / MSc | 25% – 100% tuition | With admission | Malaysia's tuition is already low, so coverage % is often high. |
| 🇦🇪 | **Dubai campuses**: AUD, University of Dubai, Heriot-Watt Dubai, Middlesex Dubai, BITS Dubai, plus AUS (Sharjah) | BSc / MSc | 10% – 100% merit / need-based | With admission | This is the main funding route **in Dubai itself**, where full scholarships are rare. |
| 🇮🇪 | Government of Ireland International Education Scholarship (GOI-IES) | MSc / PhD | €10,000 stipend + full tuition waiver | ~Jan – Mar (typical) | Effectively close to full. All non-EEA nationalities. |
| 🇩🇪 | Deutschlandstipendium | BSc / MSc | €300 / month | Per university | Germany has almost no tuition, so this covers a real share of living costs. |
| 🇮🇹 | Regional DSU grants (e.g. ER.GO, DSU Lazio, EDISU Piemonte) | BSc / MSc | Up to ~€7k / yr + tuition waiver + housing | ~Jul – Sep | Need-based. Can reach near-full funding in practice. |
| 🇦🇺 🇨🇦 | University international merit scholarships | BSc / MSc | 20% – 50% tuition (sometimes more) | With admission | Usually automatic consideration. |
| 🌍 | NGO partial awards: P.E.O. (up to US$12,500/yr), AAUW (US$20k – 50k), Zonta Amelia Earhart (US$10k, aerospace PhD), Rotary district scholarships | MSc / PhD | Varies | Yearly | Most are for women or are tied to specific fields. Already partly listed in §5d. |

### 5f. Sources (start with ~150, then grow)

**Official, priority countries:** the scholarships page of each priority university; `biasiswa.mohe.gov.my`; `studyinjapan.go.jp` + your country's Japanese embassy; A*STAR SINGA page; `academictransfer.com` (Dutch PhD jobs).
- UK: chevening.org, cscuk.fcdo.gov.uk, gatescambridge.org, the Clarendon and Rhodes pages, plus `findaphd.com` and `jobs.ac.uk` for PhD studentships.
- USA: the international financial-aid page of each priority university, plus the graduate-admissions deadlines page of each one (PhD deadlines), knight-hennessy.stanford.edu, and foreign.fulbrightonline.org + your country's Fulbright commission.

**Official, global schemes:** the official page of every scheme in §5c (EACEA Erasmus Mundus catalogue, DAAD database, si.se, stipendiumhungaricum.hu, turkiyeburslari.gov.tr, studyinkorea.go.kr, campuschina.org, rgc.edu.hk, kaust.edu.sa, and so on). Plus `euraxess.ec.europa.eu` for funded PhD/research jobs across Europe.

**Official, NGO / foundations:** rotary.org (Peace Fellowships + Global Grants) + your local Rotary district page, worldbank.org (JJ/WBGSP), opecfund.org, isdb.org, mastercardfdn.org, akdn.org, boell.de, kas.de, fes.de, aauw.org, peointernational.org, wellcome.org, inlaksfoundation.org, the Felix pages at Oxford / Reading / SOAS, alghurairfoundation.org.

**Official, partial funding:** studyinholland.nl (NL Scholarship) + each Dutch university's scholarship page; study-uk.britishcouncil.org (GREAT Scholarships); the international-scholarships page of every priority university (most partial awards live there); jasso.go.jp; hea.ie (GOI-IES); the scholarship pages of the Dubai campuses.

**Aggregators (discovery, global):** `scholars4dev.com` (fully funded lists, annual deadline calendar, and a dedicated "scholarships by global organizations and foundations" page), `opportunitydesk.org` (regular "currently open" round-ups), `yocket.com/scholarships`, `mastersportal.com/scholarships`, `edvoy.com` / `leapscholar.com` intake guides. When an aggregator finds a scheme that isn't in the DB yet, the app tries to find and add its official page automatically. If that fails, the scheme stays marked `aggregator-only` until you confirm it.

**Rankings (yearly):** QS / THE, curated by hand into `seeds/universities.yaml` each October when new rankings come out. These sites block scrapers, and rankings change only once a year anyway.

---

## 6. Scheduling: where the daily job runs

| Option | Pros | Cons |
|---|---|---|
| **A. GitHub Actions scheduled workflow** *(recommended)* | Free, runs even when your laptop is off, commits `radar.db` + `web/data/radar.json` to the repo; Vercel redeploys the site on each commit | Store the API key as a secret. Scheduled runs can be delayed a few minutes. |
| B. systemd timer on your machine (`Persistent=true`) | Simple. Catches up after boot if the machine was off at run time | Only runs when your machine is on |
| C. Plain cron | Simplest | **Silently skips** runs when the machine is off |
| D. Your VPS + cron | Always on | One more server to maintain |

Example (systemd user timer, runs at 20:00 daily):
```ini
# ~/.config/systemd/user/radar.timer
[Timer]
OnCalendar=*-*-* 20:00
Persistent=true
[Install]
WantedBy=timers.target
```

---

## 7. Project layout

```
scholarship-radar/
├── pyproject.toml
├── seeds/
│   ├── universities.yaml      # country → universities (+ ranking, URLs)
│   ├── sources.yaml           # every URL to watch: tier, adapter, js flag
│   ├── costs.yaml             # per country: typical tuition + living cost → used for est_coverage_pct
│   └── profile.yaml           # your nationality, level, fields, target countries
├── radar/
│   ├── cli.py                 # typer: fetch | extract | digest | run
│   ├── fetch.py               # httpx + playwright, robots, rate limit, cache
│   ├── normalize.py
│   ├── extract/
│   │   ├── llm.py             # schema-constrained extraction + quote validation
│   │   └── adapters/          # css adapters for stable official pages
│   ├── reconcile.py           # dedupe, official-wins, events
│   ├── predict.py             # roll last cycle's dates forward
│   ├── report/
│   │   ├── digest.py          # Telegram / email
│   │   ├── ics.py             # calendar feed
│   │   └── export.py          # web/data/radar.json for the Next.js site
│   └── db.py                  # SQLite schema + queries
└── .github/workflows/daily.yml
```

---

## 8. Milestones

1. **M1: Skeleton + seeds** (½ day): DB schema, YAML seeds (priority universities + the global schemes in §5c + NGOs/foundations in §5d + aggregators), `radar fetch` with change detection.
2. **M2: Extraction** (1 day): LLM extractor with quote validation, plus 5 CSS adapters for the most important official pages.
3. **M3: Digest + calendar** (½ day): Telegram/email digest, `.ics` feed.
4. **M4: Scheduler** (1 hr): GitHub Actions or systemd timer.
5. **M5: Dashboard** (½ day): static HTML with a "Priority" view, a "Global" view and per-country tabs, plus filters (level, funding type, closing soon).
6. **M6: Predictions + eligibility + scoring** (½ day): estimated dates, filtering by your nationality, `relevance_score`.
7. **M7: Global universities** (½ day): import top-N per country from rankings, weekly scrape of their scholarship pages.

---

## 9. Open questions (affect filtering, not architecture)
- **Your nationality**: decides eligibility for MEXT embassy timing, JDS/ADB, Orange Tulip, ASEAN schemes, MIS (developing countries only).
- **Level**: Bachelor's, Master's or PhD? This changes the list a lot: the USA is strongest for PhD (nearly always funded) and need-based undergraduate aid; the UK for Master's (Chevening, Commonwealth, Gates, Clarendon); Singapore and the UAE for PhD/MSc; the Netherlands for MSc + salaried PhD.
- **Fields of study**: lets the digest skip irrelevant schemes (e.g. MBZUAI is AI only).
