"""Merge extracted records into the database. Official sources win over aggregators."""
from __future__ import annotations

import logging
import re
import sqlite3
from urllib.parse import urlparse

from rapidfuzz import fuzz

from . import config, db

log = logging.getLogger(__name__)

_STOP = re.compile(
    r"\b(20\d\d(/\d\d(\d\d)?)?|fully[- ]funded|scholarships?|programmes?|programs?|awards?|the|for|"
    r"international|students?|of|and|in|at|\d{4}-\d{2,4})\b"
)
MERGE_FIELDS = [
    "provider", "provider_type", "host_countries", "levels", "fields", "funding_type", "covers",
    "award_amount", "award_currency", "award_period", "eligible_nationalities", "gender",
    "strings_attached", "stackable", "official_url", "deadline_tz",
]


def norm_name(name: str) -> str:
    n = re.sub(r"[^\w\s/-]", " ", name.lower())
    n = _STOP.sub(" ", n)
    return re.sub(r"\s+", " ", n).strip()


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:80] or "scholarship"


def find_match(candidates: list[dict], rec: dict, source: dict) -> dict | None:
    name = norm_name(rec["name"])
    refs = set(source.get("refs") or [])
    best, best_score = None, 0.0
    for c in candidates:
        score = fuzz.token_set_ratio(name, norm_name(c["name"]))
        if c["id"] in refs:
            score += 15  # the source is known to be about this scholarship
        if rec.get("provider") and c.get("provider"):
            if fuzz.partial_ratio(rec["provider"].lower(), c["provider"].lower()) < 50:
                score -= 15
        if score > best_score:
            best, best_score = c, score
    return best if best_score >= 90 else None


def _seats_label(n: int) -> str:
    return f"{n:,} (stated on the official page)"


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def apply_scholarship(conn: sqlite3.Connection, rec: dict, source: dict, candidates: list[dict]) -> str:
    """Returns 'new' | 'updated' | 'unchanged'."""
    official = source.get("kind") == "official"
    now = config.now_iso()
    match = find_match(candidates, rec, source)

    if match is None:
        sid = slugify(f"{rec.get('provider') or ''} {rec['name']}")
        while conn.execute("SELECT 1 FROM scholarships WHERE id=?", (sid,)).fetchone():
            sid = f"{sid}-x"
        row = {k: rec.get(k) for k in MERGE_FIELDS}
        row.update({
            "id": sid, "name": rec["name"],
            "deadline": rec.get("deadline"), "opens_on": rec.get("opens_on"),
            "date_precision": rec.get("date_precision", "day"), "is_estimate": False,
            "evidence_quote": rec.get("evidence_quote"),
            "status_override": "discontinued" if rec.get("page_status") == "discontinued" and official else None,
            "source_tier": "official" if official else "aggregator",
            "source_id": source["id"], "origin": "scraped",
            "last_verified_official": now if official else None,
            "notes": None if official else "Found on an aggregator; not yet verified on an official page.",
            "first_seen": now, "updated_at": now,
        })
        if official and rec.get("seats_count"):
            row.update({"seats_count": rec["seats_count"], "seats_quote": rec["seats_quote"],
                        "seats_label": _seats_label(rec["seats_count"]), "seats_source": source["url"]})
        if not row.get("eligible_nationalities"):
            row["eligible_nationalities"] = ["LISTED"]
        db.upsert(conn, "scholarships", row)
        candidates.append(db.row_to_dict(conn.execute("SELECT * FROM scholarships WHERE id=?", (sid,)).fetchone()))
        db.add_event(conn, "new", "scholarship", sid, f"New: {rec['name']} ({row['funding_type']})")
        if not official:
            _maybe_add_official_source(conn, rec, source, sid)
        return "new"

    trusted = official or (match.get("source_tier") in ("seed", "aggregator") and not match.get("last_verified_official"))
    changes: dict = {}
    for f in MERGE_FIELDS:
        new = rec.get(f)
        if _empty(new) or new == match.get(f):
            continue
        if trusted or _empty(match.get(f)):
            changes[f] = new

    for f in ("deadline", "opens_on"):
        new = rec.get(f)
        if not new:
            continue
        if new == match.get(f):
            # Same date, but an official page now states it: the estimate becomes confirmed.
            uncertain = match.get("is_estimate") or match.get("date_precision") == "month"
            if official and uncertain and rec.get("date_precision", "day") == "day":
                changes.update({"is_estimate": False, "estimate_basis": None, "date_precision": "day",
                                "evidence_quote": rec.get("evidence_quote")})
                if f == "deadline":
                    db.add_event(conn, "deadline_confirmed", "scholarship", match["id"],
                                 f"{match['name']}: deadline {new} confirmed ({source['id']})", None, new)
            continue
        if trusted:
            changes[f] = new
            changes["date_precision"] = rec.get("date_precision", "day")
            changes["is_estimate"] = False
            changes["estimate_basis"] = None
            changes["evidence_quote"] = rec.get("evidence_quote")
            if f == "deadline":
                kind = "deadline_confirmed" if match.get("is_estimate") else "deadline_changed"
                db.add_event(conn, kind, "scholarship", match["id"],
                             f"{match['name']}: deadline {match.get('deadline') or 'unknown'} → {new}"
                             f" ({source['id']})", match.get("deadline"), new)
        else:
            note = f"{source['id']} (aggregator) says {f} = {new}; official record says {match.get(f)}"
            if note != match.get("conflict_note"):
                changes["conflict_note"] = note

    # Seat counts only come from official pages, each backed by its quote.
    if official and rec.get("seats_count") and rec["seats_count"] != match.get("seats_count"):
        changes.update({"seats_count": rec["seats_count"], "seats_quote": rec["seats_quote"],
                        "seats_label": _seats_label(rec["seats_count"]),
                        "seats_source": rec.get("official_url") or source["url"], "seats_unofficial": False})

    page_status = rec.get("page_status")
    if page_status == "discontinued" and match.get("status_override") != "discontinued":
        if official:
            changes["status_override"] = "discontinued"
            changes["evidence_quote"] = rec.get("status_quote") or match.get("evidence_quote")
            db.add_event(conn, "discontinued", "scholarship", match["id"],
                         f"{match['name']} is discontinued (official page: {source['url']})")
        elif match.get("status_override") is None:
            changes["status_override"] = "disputed"
            changes["conflict_note"] = f"{source['id']} says this scheme was discontinued; not confirmed officially"
            db.add_event(conn, "disputed", "scholarship", match["id"],
                         f"{match['name']}: an aggregator says it was discontinued (unconfirmed)")
    elif official and match.get("status_override") == "disputed" and page_status in ("open", "upcoming"):
        changes["status_override"] = None
        changes["conflict_note"] = None

    if official:
        changes["last_verified_official"] = now
        changes["source_tier"] = "official"
        changes["source_id"] = source["id"]
    if not changes:
        return "unchanged"
    changes["updated_at"] = now
    db.update(conn, "scholarships", match["id"], changes)
    match.update(changes)
    return "updated"


def _maybe_add_official_source(conn, rec: dict, source: dict, sid: str) -> None:
    url = rec.get("official_url")
    if not url or not url.startswith("http"):
        return
    if urlparse(url).netloc == urlparse(source["url"]).netloc:
        return
    src_id = f"auto-{sid}"[:90]
    if conn.execute("SELECT 1 FROM sources WHERE url=? OR id=?", (url, src_id)).fetchone():
        return
    db.upsert(conn, "sources", {
        "id": src_id, "url": url, "kind": "official", "country": (rec.get("host_countries") or [None])[0],
        "refs": [sid], "js": False, "frequency": "weekly", "active": 1,
    })
    db.add_event(conn, "source_added", "source", src_id, f"Auto-added official page for {rec['name']}: {url}")


def apply_intake(conn: sqlite3.Connection, rec: dict, universities: list[dict]) -> None:
    uni_id = None
    best = 0
    for u in universities:
        s = fuzz.token_set_ratio(rec["university_name"].lower(), u["name"].lower())
        if s > best:
            best, uni_id = s, u["id"]
    if best < 85:
        uni_id = None
    conn.execute(
        """INSERT INTO intakes (university_id, university_name, level, term, app_opens, app_deadline,
                                is_estimate, source_id, evidence_quote, last_verified)
           VALUES (?,?,?,?,?,?,0,?,?,?)
           ON CONFLICT(university_name, level, term) DO UPDATE SET
             app_opens=COALESCE(excluded.app_opens, app_opens),
             app_deadline=COALESCE(excluded.app_deadline, app_deadline),
             is_estimate=0, source_id=excluded.source_id, evidence_quote=excluded.evidence_quote,
             last_verified=excluded.last_verified""",
        (uni_id, rec["university_name"], rec["level"], rec["term"], rec["app_opens"], rec["app_deadline"],
         rec["source_id"], rec["evidence_quote"], config.now_iso()),
    )
