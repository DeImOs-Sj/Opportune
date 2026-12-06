"""End-of-day digest: what's closing, what's new, what changed."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import date

from .. import analyze, config, db
from .fmt import ELIG_LABEL, days_left, fmt_date, hosts_label, money_label


def _line(s: dict, show_deadline: bool = True) -> str:
    parts = [f"**{s['name']}**", f"({s.get('provider') or '?'})", f"— {hosts_label(s)}"]
    out = " ".join(parts)
    details = [money_label(s)]
    if show_deadline:
        dl = fmt_date(s.get("deadline"), s.get("date_precision"), bool(s.get("is_estimate")))
        left = days_left(s.get("deadline"), s.get("date_precision"))
        details.append(f"deadline {dl}" + (f" ({left}d left)" if left is not None and 0 <= left <= 60 else ""))
    if s.get("eligibility") and s["eligibility"] != "eligible":
        details.append(ELIG_LABEL[s["eligibility"]])
    if s.get("gender") == "female":
        details.append("women only")
    if s.get("strings_attached"):
        details.append(f"⚠️ {s['strings_attached']}")
    if s.get("status") == "disputed":
        details.append("⚠️ disputed: sources conflict")
    if s.get("source_tier") == "aggregator":
        details.append("unverified (aggregator)")
    out += "\n  " + " · ".join(details)
    if s.get("official_url"):
        out += f"\n  {s['official_url']}"
    return out


def _qualifies(s: dict, min_cov: float) -> bool:
    if s.get("relevance_score") is None:
        return False
    if s.get("funding_type") in ("full", "salaried"):
        return True
    cov = s.get("est_coverage_pct")
    return cov is None or cov >= min_cov


def stacking_combos(items: list[dict]) -> list[tuple[str, list[dict], float]]:
    """Partial awards at the same university/country that together reach ≥75% coverage."""
    groups: dict[str, list[dict]] = {}
    for s in items:
        if s.get("funding_type") not in ("partial", "full_tuition") or s.get("stackable") == 0:
            continue
        if s.get("est_coverage_pct") is None or s.get("relevance_score") is None:
            continue
        key = s.get("university_id") or (s.get("host_countries") or ["?"])[0]
        groups.setdefault(key, []).append(s)
    combos = []
    for key, g in groups.items():
        # Only combine awards where at least one is explicitly stackable.
        if len(g) < 2 or not any(x.get("stackable") == 1 for x in g):
            continue
        g = sorted(g, key=lambda x: -x["est_coverage_pct"])[:3]
        total = min(100.0, sum(x["est_coverage_pct"] for x in g))
        if total >= 75:
            combos.append((key, g, total))
    return combos


def build(conn: sqlite3.Connection) -> tuple[str, dict]:
    prof = config.profile()
    dg = prof.get("digest") or {}
    min_cov = dg.get("min_coverage_pct", 25)
    max_items = dg.get("max_items_per_section", 12)
    t = config.today()
    last = db.get_meta(conn, "last_digest_at")
    allrows = db.rows(conn, "SELECT * FROM scholarships")
    by_id = {s["id"]: s for s in allrows}
    shown: set[str] = set()
    out: list[str] = [f"# 🎓 Scholarship Radar — {t:%a %-d %b %Y}", ""]

    total_live = sum(1 for s in allrows if s.get("relevance_score") is not None)
    full_live = sum(1 for s in allrows if s.get("relevance_score") is not None and s["funding_type"] in ("full", "salaried"))
    out.append(f"Tracking **{len(allrows)}** opportunities · **{total_live}** match your profile "
               f"(**{full_live}** fully funded).")
    if not prof.get("nationality"):
        out.append("_Tip: set `nationality` in seeds/profile.yaml for exact eligibility._")
    out.append("")

    # 🔥 Closing soon
    closing = sorted((s for s in allrows if s.get("status") == "closing_soon" and _qualifies(s, min_cov)),
                     key=lambda s: s["deadline"])
    if closing:
        out.append(f"## 🔥 Closing in ≤{dg.get('closing_soon_days', 14)} days")
        for s in closing[:max_items]:
            out.append("- " + _line(s))
            shown.add(s["id"])
        out.append("")

    # 🆕 New since last digest
    events = db.rows(conn, "SELECT * FROM events WHERE at > ? ORDER BY id", (last or "",))
    if last is None:
        out.append(f"## 🆕 First run\nLoaded **{len(allrows)}** opportunities. From tomorrow, this section lists "
                   "only new finds.\n")
    else:
        new_ids = [e["entity_id"] for e in events if e["kind"] == "new" and e["entity_id"] in by_id]
        new = [by_id[i] for i in dict.fromkeys(new_ids)]
        new_full = [s for s in new if s["funding_type"] in ("full", "salaried") and s.get("relevance_score") is not None]
        new_part = [s for s in new if s["funding_type"] not in ("full", "salaried") and _qualifies(s, min_cov)]
        if new_full or new_part:
            out.append("## 🆕 New today")
            if new_full:
                out.append("### 💰 Fully funded")
                out += ["- " + _line(s) for s in sorted(new_full, key=lambda x: -x["relevance_score"])[:max_items]]
            if new_part:
                out.append(f"### 🪙 Partial (covers ≥{min_cov}% or amount not stated)")
                out += ["- " + _line(s) for s in sorted(new_part, key=lambda x: -x["relevance_score"])[:max_items]]
            shown.update(s["id"] for s in new_full + new_part)
            out.append("")

    # 🧩 Stacking combos (only report combos not seen before)
    seen = set((db.get_meta(conn, "combos_seen") or "").split(","))
    fresh = []
    for key, g, total in stacking_combos(allrows):
        h = hashlib.sha1(",".join(sorted(x["id"] for x in g)).encode()).hexdigest()[:10]
        if h not in seen:
            fresh.append((key, g, total))
            seen.add(h)
    if fresh:
        out.append("## 🧩 Stacking combos (partial awards that add up)")
        for key, g, total in fresh[:5]:
            out.append(f"- **{config.country_label(key) if len(key) == 2 else key}**: ≈{total:.0f}% of costs → "
                       + " + ".join(f"{x['name']} (≈{x['est_coverage_pct']:.0f}%)" for x in g))
        out.append("")
    db.set_meta(conn, "combos_seen", ",".join(sorted(x for x in seen if x)))

    # ✏️ Changes
    change_kinds = {"deadline_changed": "✏️", "deadline_confirmed": "✅", "opened": "🟢", "closed": "🔒",
                    "discontinued": "⛔", "disputed": "⚠️", "source_added": "➕"}
    changes = [e for e in events if e["kind"] in change_kinds]
    if changes and last is not None:
        out.append("## ✏️ Changes")
        out += [f"- {change_kinds[e['kind']]} {e['summary']}" for e in changes[: max_items * 2]]
        out.append("")

    # 📅 Opening soon
    horizon = dg.get("opening_soon_days", 30)
    opening = []
    for s in allrows:
        if not s.get("opens_on") or s.get("relevance_score") is None or not _qualifies(s, min_cov):
            continue
        d = (date.fromisoformat(s["opens_on"]) - t).days
        if 0 <= d <= horizon:
            opening.append((d, s))
    if opening:
        out.append(f"## 📅 Opening in the next {horizon} days")
        for d, s in sorted(opening, key=lambda x: x[0])[:max_items]:
            op = fmt_date(s["opens_on"], s.get("date_precision"), bool(s.get("is_estimate")))
            out.append(f"- opens {op}: " + _line(s, show_deadline=True))
            shown.add(s["id"])
        out.append("")

    # 🌍 Wildcards: best opportunities outside priority countries
    n_wild = dg.get("wildcards", 3)
    wild = [s for s in allrows if s["id"] not in shown and _qualifies(s, min_cov) and not analyze.is_priority(s)
            and s.get("status") in ("open", "closing_soon", "upcoming", "expected")]
    wild.sort(key=lambda s: -s["relevance_score"])
    if wild and n_wild:
        out.append("## 🌍 Wildcards (outside your priority countries)")
        out += ["- " + _line(s) for s in wild[:n_wild]]
        out.append("")

    # ⚠️ Broken sources
    broken = db.rows(conn, "SELECT id, url, last_error, fail_streak FROM sources WHERE active=1 AND fail_streak>=3")
    if broken:
        out.append("## ⚠️ Broken sources (check or update the URL in seeds/sources.yaml)")
        out += [f"- `{b['id']}` ({b['fail_streak']} fails): {b['last_error']} — {b['url']}" for b in broken]
        out.append("")

    site = os.environ.get("SITE_URL", "").rstrip("/")
    out.append(f"_Website: {site} · Calendar: {site}/calendar.ics_" if site
               else "_Website: run `npm run dev` in web/ · Calendar: web/public/calendar.ics_")
    summary = {"closing": len(closing), "events": len(events), "broken": len(broken)}
    return "\n".join(out).strip() + "\n", summary


def mark_sent(conn: sqlite3.Connection) -> None:
    db.set_meta(conn, "last_digest_at", config.now_iso())
    conn.commit()
