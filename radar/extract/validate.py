"""Turn raw extraction output into clean records, rejecting unsupported dates."""
from __future__ import annotations

import logging
import re
from datetime import date

from .. import config
from ..normalize import quote_in_text

log = logging.getLogger(__name__)

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]


def parse_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        d = date.fromisoformat(s.strip()[:10])
    except ValueError:
        return None
    t = config.today()
    if not (t.year - 1 <= d.year <= t.year + 3):
        return None
    return d


def date_mentioned(d: date, quote: str) -> bool:
    """The quote should mention the date itself (year, month name, or numeric form)."""
    q = quote.lower()
    if str(d.year) in q:
        return True
    month = MONTHS[d.month - 1]
    if month in q or month[:3] in re.findall(r"[a-z]+", q):
        return True
    numeric = [f"{d.day}.{d.month}", f"{d.day:02d}.{d.month:02d}", f"{d.day}/{d.month}", f"{d.month}/{d.day}"]
    return any(n in q for n in numeric)


def tri(v: str | None) -> bool | None:
    return {"yes": True, "no": False}.get((v or "").lower())


def clean_scholarship(raw: dict, page_text: str, source: dict) -> dict | None:
    name = (raw.get("name") or "").strip()
    if len(name) < 4:
        return None
    quote = (raw.get("evidence_quote") or "").strip()
    quote_ok = quote_in_text(quote, page_text)

    rec = {
        "name": name,
        "provider": (raw.get("provider") or "").strip() or None,
        "provider_type": raw.get("provider_type") or None,
        "host_countries": [c.strip().upper() for c in raw.get("host_countries") or [] if c.strip()],
        "levels": raw.get("levels") or [],
        "fields": [f.strip().lower() for f in raw.get("fields") or [] if f.strip()],
        "funding_type": raw.get("funding_type") or "partial",
        "covers": {k: v for k, v in {"tuition": tri(raw.get("covers_tuition")),
                                     "stipend": tri(raw.get("covers_stipend"))}.items() if v is not None},
        "award_amount": raw.get("award_amount") or None,
        "award_currency": (raw.get("award_currency") or "").strip().upper() or None,
        "award_period": None if raw.get("award_period") in (None, "", "unknown") else raw["award_period"],
        "eligible_nationalities": [e.strip().upper() for e in raw.get("eligible_nationalities") or [] if e.strip()],
        "gender": "female" if tri(raw.get("women_only")) else None,
        "strings_attached": (raw.get("strings_attached") or "").strip() or None,
        "stackable": tri(raw.get("stackable")),
        "official_url": (raw.get("official_url") or "").strip() or (source["url"] if source.get("kind") == "official" else None),
        "deadline_tz": (raw.get("deadline_tz") or "").strip() or None,
        "date_precision": raw.get("date_precision") or "day",
        "page_status": raw.get("status_on_page") or "unknown",
        "status_quote_ok": quote_in_text(raw.get("status_quote"), page_text),
        "status_quote": (raw.get("status_quote") or "").strip() or None,
        "deadline": None,
        "opens_on": None,
        "evidence_quote": None,
    }

    for field in ("deadline", "opens_on"):
        d = parse_date(raw.get(field))
        if d is None:
            continue
        if quote_ok and date_mentioned(d, quote):
            rec[field] = d.isoformat()
            rec["evidence_quote"] = quote
        else:
            log.info("dropped %s %s for '%s' (%s): no verbatim supporting quote",
                     field, d, name, source["id"])

    rec.update(clean_seats(raw, page_text))

    # "discontinued" must be backed by an exact sentence too.
    if rec["page_status"] == "discontinued" and not rec["status_quote_ok"]:
        rec["page_status"] = "unknown"
    return rec


def seats_mentioned(n: int, quote: str) -> bool:
    """The quote must contain the number itself: 1000, 1,000, 1.000 or 1 000."""
    digits = re.findall(r"\d[\d,. \u00a0]*\d|\d", quote)
    return any(int(re.sub(r"[^\d]", "", d)) == n for d in digits)


def clean_seats(raw: dict, page_text: str) -> dict:
    n = raw.get("seats_count") or 0
    quote = (raw.get("seats_quote") or "").strip()
    if not isinstance(n, int) or not 0 < n < 100_000 or not quote_in_text(quote, page_text):
        return {}
    if not seats_mentioned(n, quote):
        return {}
    return {"seats_count": n, "seats_quote": quote}


def clean_intake(raw: dict, page_text: str, source: dict) -> dict | None:
    quote = (raw.get("evidence_quote") or "").strip()
    if not quote_in_text(quote, page_text):
        return None
    out = {"university_name": (raw.get("university_name") or "").strip(), "level": raw.get("level"),
           "term": (raw.get("term") or "").strip(), "evidence_quote": quote, "source_id": source["id"]}
    for field in ("app_opens", "app_deadline"):
        d = parse_date(raw.get(field))
        out[field] = d.isoformat() if d and date_mentioned(d, quote) else None
    if not out["university_name"] or not out["term"] or not (out["app_opens"] or out["app_deadline"]):
        return None
    return out
