"""calendar.ics: subscribe on your phone to see deadlines and opening dates."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

from .. import config, db
from .fmt import money_label


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    out, b = [], line.encode("utf-8")
    while len(b) > 74:
        cut = 74
        while (b[cut] & 0xC0) == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(b[:cut].decode("utf-8"))
        b = b[cut:]
    out.append(b.decode("utf-8"))
    return "\r\n ".join(out)


def build(conn: sqlite3.Connection, path: Path) -> int:
    stamp = config.now_iso().replace("-", "").replace(":", "").split("+")[0] + "Z"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Scholarship Radar//EN", "CALSCALE:GREGORIAN",
             "X-WR-CALNAME:Scholarship Radar", "X-WR-CALDESC:Scholarship deadlines and opening dates"]
    n = 0
    rows = db.rows(conn, "SELECT * FROM scholarships WHERE relevance_score IS NOT NULL")
    for s in rows:
        for field, label in (("deadline", "Deadline"), ("opens_on", "Opens")):
            if not s.get(field):
                continue
            d = date.fromisoformat(s[field])
            if d < config.today() - timedelta(days=30):
                continue
            est = " (estimate)" if s.get("is_estimate") or s.get("date_precision") == "month" else ""
            summary = f"{label}: {s['name']}{est}"
            desc = f"{money_label(s)}\n{s.get('provider') or ''}\n{s.get('official_url') or ''}"
            if s.get("date_precision") == "month":
                desc = "Month-level estimate: exact day not announced yet.\n" + desc
            ev = ["BEGIN:VEVENT", f"UID:{s['id']}-{field}@scholarship-radar", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{_esc(summary)}",
                  f"DESCRIPTION:{_esc(desc)}"]
            if s.get("official_url"):
                ev.append(f"URL:{s['official_url']}")
            if field == "deadline":
                ev += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc('Deadline in 7 days: ' + s['name'])}",
                       "TRIGGER:-P7D", "END:VALARM"]
            ev.append("END:VEVENT")
            lines += ev
            n += 1
    lines.append("END:VCALENDAR")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\r\n".join(_fold(ln) for ln in lines) + "\r\n", encoding="utf-8")
    return n
