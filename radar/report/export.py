"""web/data/radar.json: everything the website and the reminder emails need, in one file.

The Next.js site in web/ reads this at build time. The pipeline rewrites it on every run, and
the GitHub Actions workflow commits it, which makes Vercel redeploy the site.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .. import analyze, config, db
from .digest import _qualifies
from .fmt import FUNDING_LABEL, STATUS_LABEL, fmt_date, money_label

SCHEMA_VERSION = 1
DEFAULT_REMINDERS = {"days_before": [30, 14, 7, 3, 1], "opening_days_before": [7, 0], "weekly_overview": "monday",
                     "overview_days": 45}


def _seats(s: dict) -> dict | None:
    if not (s.get("seats_count") or s.get("seats_label")):
        return None
    return {"count": s.get("seats_count"), "label": s.get("seats_label") or f"{s['seats_count']:,}",
            "source": s.get("seats_source"), "unofficial": bool(s.get("seats_unofficial")),
            "quote": s.get("seats_quote")}


def item(s: dict, unis: dict[str, dict], min_cov: float) -> dict:
    est = bool(s.get("is_estimate"))
    prec = s.get("date_precision") or "day"
    uni = unis.get(s.get("university_id") or "")
    return {
        "id": s["id"], "name": s["name"], "provider": s.get("provider"), "provider_type": s.get("provider_type"),
        "university": {"id": uni["id"], "name": uni["name"], "website": uni.get("website")} if uni else None,
        "host_countries": s.get("host_countries") or [], "levels": s.get("levels") or [],
        "fields": s.get("fields") or [],
        "funding_type": s.get("funding_type"),
        "funding_label": FUNDING_LABEL.get(s.get("funding_type") or "", s.get("funding_type") or "?"),
        "money": money_label(s),
        "covers": s.get("covers") or {},
        "award": {"amount": s.get("award_amount"), "currency": s.get("award_currency"),
                  "period": s.get("award_period"), "eur": s.get("award_eur")} if s.get("award_amount") else None,
        "coverage_pct": None if s.get("est_coverage_pct") is None else round(s["est_coverage_pct"]),
        "stackable": None if s.get("stackable") is None else bool(s["stackable"]),
        "strings_attached": s.get("strings_attached"),
        "eligible_nationalities": s.get("eligible_nationalities") or [],
        "women_only": s.get("gender") == "female",
        "status": s.get("status"), "status_label": STATUS_LABEL.get(s.get("status") or "", s.get("status") or "?"),
        "deadline": s.get("deadline"), "deadline_label": fmt_date(s.get("deadline"), prec, est),
        "deadline_tz": s.get("deadline_tz"),
        "opens_on": s.get("opens_on"),
        "opens_label": fmt_date(s["opens_on"], prec, est) if s.get("opens_on") else None,
        "date_precision": prec, "is_estimate": est, "estimate_basis": s.get("estimate_basis"),
        "seats": _seats(s),
        # Only this flag depends on the site owner's profile: it picks what goes into their
        # reminder emails. Visitors set their own countries, level and passport in the browser.
        "remind": _qualifies(s, min_cov) and s.get("funding_type") != "loan",
        "official_url": s.get("official_url"), "evidence_quote": s.get("evidence_quote"),
        "source_tier": s.get("source_tier"),
        "last_verified": (s.get("last_verified_official") or "")[:10] or None,
        "conflict_note": s.get("conflict_note"), "notes": s.get("notes"),
    }


def build(conn: sqlite3.Connection, path: Path) -> int:
    prof = config.profile()
    min_cov = float((prof.get("digest") or {}).get("min_coverage_pct", 25))
    unis = {u["id"]: u for u in db.rows(conn, "SELECT * FROM universities ORDER BY tier DESC, country, rank_order")}
    rows = db.rows(conn, "SELECT * FROM scholarships")
    items = [item(s, unis, min_cov) for s in rows]

    award_counts: dict[str, int] = {}
    for s in rows:
        if s.get("university_id"):
            award_counts[s["university_id"]] = award_counts.get(s["university_id"], 0) + 1
    intakes = db.rows(conn, "SELECT * FROM intakes ORDER BY app_deadline")
    universities = []
    for u in unis.values():
        universities.append({
            "id": u["id"], "name": u["name"], "country": u["country"], "city": u.get("city"),
            "rank": u.get("rank_order"), "website": u.get("website"),
            "notes": u.get("notes"), "awards": award_counts.get(u["id"], 0),
            "intakes": [{"level": i["level"], "term": i["term"], "opens": i.get("app_opens"),
                         "deadline": i.get("app_deadline"), "estimate": bool(i.get("is_estimate"))}
                        for i in intakes if i.get("university_id") == u["id"]],
        })

    countries = {c for i in items for c in i["host_countries"]} | {u["country"] for u in universities}
    data = {
        "schema": SCHEMA_VERSION,
        "generated": config.today().isoformat(),
        "closing_soon_days": int((prof.get("digest") or {}).get("closing_soon_days", 14)),
        "nationality_groups": {k: sorted(v) for k, v in analyze.GROUPS.items()},
        "unknown_nationality_tags": sorted(analyze.UNKNOWN_TAGS),
        "reminders": {**DEFAULT_REMINDERS, **(prof.get("reminders") or {})},
        "countries": {c: {"name": config.COUNTRY_NAMES.get(c, c), "flag": config.FLAGS.get(c, "")}
                      for c in sorted(countries) if c},
        "sources": conn.execute("SELECT COUNT(*) FROM sources WHERE active=1").fetchone()[0],
        "items": items,
        "universities": universities,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(items)
