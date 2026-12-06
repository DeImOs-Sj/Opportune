"""Load seeds/*.yaml into the database.

Seeds are the starting point; scraped data wins. A seeded scholarship is inserted once
and afterwards only updated if nothing official has verified it yet.
"""
from __future__ import annotations

import sqlite3
from datetime import date

from . import config, db


def _iso(v) -> str | None:
    if v is None or v == "":
        return None
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def scholarship_from_seed(s: dict) -> dict:
    award = s.get("award") or {}
    return {
        "id": s["id"],
        "name": s["name"],
        "provider": s.get("provider"),
        "provider_type": s.get("provider_type"),
        "university_id": s.get("university"),
        "host_countries": s.get("host_countries", []),
        "levels": s.get("levels", []),
        "fields": s.get("fields", []),
        "funding_type": s.get("funding_type", "partial"),
        "covers": s.get("covers", {}),
        "award_amount": award.get("amount"),
        "award_currency": award.get("currency"),
        "award_period": award.get("period"),
        "stackable": s.get("stackable"),
        "strings_attached": s.get("strings_attached"),
        "eligible_nationalities": s.get("eligible", ["LISTED"]),
        "gender": s.get("gender"),
        "opens_on": _iso(s.get("opens_on")),
        "deadline": _iso(s.get("deadline")),
        "deadline_tz": s.get("deadline_tz"),
        "date_precision": s.get("precision", "day"),
        "is_estimate": bool(s.get("estimate", False)),
        "estimate_basis": "typical yearly window (research, Nov 2026)" if s.get("estimate") else None,
        "recurring": bool(s.get("recurring", True)),
        "status_override": s.get("status"),
        "official_url": s.get("official_url"),
        "evidence_quote": s.get("evidence_quote"),
        "notes": s.get("notes"),
        "source_tier": "seed",
        "origin": "seed",
    }


def load_seats(conn: sqlite3.Connection) -> int:
    """seeds/seats.yaml → seats_* columns. A count the scrape confirmed with a quote is kept."""
    try:
        seats = config.load_yaml("seats.yaml") or {}
    except FileNotFoundError:
        return 0
    n = 0
    for sid, s in seats.items():
        row = conn.execute("SELECT seats_quote FROM scholarships WHERE id=?", (sid,)).fetchone()
        if row is None or row["seats_quote"]:
            continue
        db.update(conn, "scholarships", sid, {
            "seats_count": s.get("count"), "seats_label": s.get("label"),
            "seats_source": s.get("source"), "seats_unofficial": bool(s.get("unofficial", False)),
        })
        n += 1
    return n


def load(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {"universities": 0, "scholarships_new": 0, "scholarships_refreshed": 0, "sources": 0}
    priority = set((config.profile().get("priority_countries") or {}).keys())

    for country, unis in (config.load_yaml("universities.yaml") or {}).items():
        for i, u in enumerate(unis):
            db.upsert(conn, "universities", {
                "id": u["id"], "name": u["name"], "country": country, "city": u.get("city"),
                "tier": "priority" if country in priority else "global",
                "rank_order": i + 1, "website": u.get("website"), "notes": u.get("notes"),
            })
            counts["universities"] += 1

    now = config.now_iso()
    for s in config.load_yaml("scholarships.yaml") or []:
        rec = scholarship_from_seed(s)
        existing = conn.execute(
            "SELECT origin, last_verified_official, deadline FROM scholarships WHERE id=?", (rec["id"],)
        ).fetchone()
        if existing is None:
            rec["first_seen"] = now
            rec["updated_at"] = now
            db.upsert(conn, "scholarships", rec)
            counts["scholarships_new"] += 1
        elif existing["origin"] == "seed" and not existing["last_verified_official"]:
            # Seed edits apply until a scrape has verified the record, with two exceptions:
            # - a seed date that has already passed would undo the predictor's roll-forward
            #   (and re-fire a "closed" event every day), so dates are left alone then;
            # - a status override is only applied when the seed sets one, so an
            #   aggregator-raised "disputed" isn't wiped on every run.
            rec.pop("origin")
            seed_dl = rec.get("deadline")
            if existing["deadline"] and (not seed_dl or seed_dl < config.today().isoformat()):
                for k in ("deadline", "opens_on", "is_estimate", "estimate_basis", "date_precision"):
                    rec.pop(k, None)
            if not rec.get("status_override"):
                rec.pop("status_override", None)
            db.update(conn, "scholarships", rec["id"], {k: v for k, v in rec.items() if k != "id"})
            counts["scholarships_refreshed"] += 1

    counts["seats"] = load_seats(conn)

    seen_sources = set()
    for src in config.load_yaml("sources.yaml") or []:
        seen_sources.add(src["id"])
        existing = conn.execute("SELECT id FROM sources WHERE id=?", (src["id"],)).fetchone()
        data = {
            "id": src["id"], "url": src["url"], "kind": src.get("kind", "official"),
            "country": src.get("country"), "refs": src.get("refs", []),
            "js": bool(src.get("js", False)), "frequency": src.get("frequency", "daily"),
            "active": 0 if src.get("enabled") is False else 1,
        }
        if existing:
            db.update(conn, "sources", src["id"], {k: v for k, v in data.items() if k != "id"})
        else:
            db.upsert(conn, "sources", data)
        counts["sources"] += 1
    # Sources removed from the YAML are deactivated (history is kept).
    for r in conn.execute("SELECT id FROM sources WHERE active=1").fetchall():
        if r["id"] not in seen_sources:
            conn.execute("UPDATE sources SET active=0 WHERE id=?", (r["id"],))

    conn.commit()
    return counts
