"""Predict next-cycle dates, compute status, coverage, eligibility and relevance score."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from . import config, db

EEA = set("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE IS LI NO CH".split())
ASEAN = set("BN KH ID LA MY MM PH SG TH VN TL".split())
AFRICA = set(("DZ AO BJ BW BF BI CV CM CF TD KM CG CD CI DJ EG GQ ER SZ ET GA GM GH GN GW KE LS LR LY MG MW ML "
              "MR MU MA MZ NA NE NG RW ST SN SC SL SO ZA SS SD TZ TG TN UG ZM ZW").split())
ARAB = set("DZ BH KM DJ EG IQ JO KW LB LY MR MA OM PS QA SA SO SD SY TN AE YE".split())
GROUPS = {"EEA": EEA, "ASEAN": ASEAN, "AFRICA": AFRICA, "ARAB": ARAB}
UNKNOWN_TAGS = {"DEVELOPING", "COMMONWEALTH", "LISTED", "PARTNER"}
ACTIVE = ("open", "closing_soon")


# ───────────── dates ─────────────
def _shift_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + years, day=28)


def predict(conn: sqlite3.Connection) -> int:
    """Roll past deadlines of recurring schemes forward to the next expected cycle."""
    t = config.today()
    rolled = 0
    for s in db.rows(conn, "SELECT * FROM scholarships WHERE recurring=1 AND deadline IS NOT NULL "
                           "AND (status_override IS NULL OR status_override != 'discontinued')"):
        dl = date.fromisoformat(s["deadline"])
        if effective_deadline(s) >= t:
            continue
        years = t.year - dl.year
        new_dl = _shift_year(dl, years)
        if new_dl < t:
            years += 1
            new_dl = _shift_year(dl, years)
        new_opens = None
        if s.get("opens_on"):
            op = date.fromisoformat(s["opens_on"])
            new_opens = _shift_year(op, years).isoformat() if op <= dl else s["opens_on"]
        db.update(conn, "scholarships", s["id"], {
            "deadline": new_dl.isoformat(), "opens_on": new_opens, "is_estimate": True,
            "estimate_basis": f"rolled forward from the {dl.isoformat()} cycle",
            "date_precision": s.get("date_precision") or "day",
            "updated_at": config.now_iso(),
        })
        if not s.get("is_estimate"):
            db.add_event(conn, "closed", "scholarship", s["id"],
                         f"{s['name']}: {dl.isoformat()} deadline passed; next cycle expected ~{new_dl:%b %Y}")
        rolled += 1
    conn.commit()
    return rolled


def effective_deadline(s: dict) -> date | None:
    """Month-precision dates ("~Dec 2026") count until the end of that month."""
    if not s.get("deadline"):
        return None
    d = date.fromisoformat(s["deadline"])
    if s.get("date_precision") == "month":
        nxt = d.replace(day=28) + timedelta(days=4)
        return nxt - timedelta(days=nxt.day)
    return d


def compute_status(s: dict, t: date, closing_days: int) -> str:
    if s.get("status_override") in ("discontinued", "disputed"):
        return s["status_override"]
    dl = effective_deadline(s)
    op = date.fromisoformat(s["opens_on"]) if s.get("opens_on") else None
    if dl is None:
        return "rolling"  # no fixed date known: per intake / rolling / not announced
    if dl < t:
        return "closed"
    if op and t < op:
        return "upcoming"
    if (dl - t).days <= closing_days:
        return "closing_soon"
    return "expected" if s.get("is_estimate") else "open"


# ───────────── money ─────────────
def award_eur(s: dict) -> float | None:
    amount, cur, period = s.get("award_amount"), s.get("award_currency"), s.get("award_period")
    if not amount or period == "pct_tuition":
        return None
    rate = (config.costs().get("eur_rates") or {}).get(cur or "EUR")
    return round(amount * rate, 2) if rate else None


def _cost_country(s: dict) -> str:
    for c in s.get("host_countries") or []:
        if c not in ("ANY", "EU", "INT"):
            return c
    return "default"


def _level(s: dict) -> str:
    wanted = config.profile().get("levels") or []
    for lvl in s.get("levels") or []:
        if lvl in wanted:
            return lvl
    return (s.get("levels") or ["master"])[0]


def coverage(s: dict) -> float | None:
    ft = s.get("funding_type")
    if ft in ("full", "salaried"):
        return 100.0
    if ft == "loan":
        return 0.0
    cs = config.costs()
    c = cs["countries"].get(_cost_country(s)) or cs["countries"]["default"]
    lvl = _level(s)
    tuition = c["tuition"].get(lvl, 0)
    total = tuition + c["living"]
    if total <= 0:
        return None
    if ft == "full_tuition":
        return round(100 * tuition / total, 1)
    if s.get("award_period") == "pct_tuition" and s.get("award_amount"):
        return round(min(100, s["award_amount"] * tuition / total), 1)
    eur = award_eur(s)
    if eur is None:
        return None
    years = (cs.get("program_years") or {}).get(lvl, 1.5)
    per_year = {"one_time": eur / years, "per_year": eur, "per_month": eur * 12}.get(s.get("award_period"), eur)
    return round(min(100.0, 100 * per_year / total), 1)


# ───────────── fit ─────────────
def eligibility(s: dict, nationality: str | None, gender: str | None) -> str:
    if s.get("gender") == "female" and gender != "female":
        return "unknown" if gender is None else "not_eligible"
    tags = set(s.get("eligible_nationalities") or ["LISTED"])
    if "ALL" in tags:
        return "eligible"
    if not nationality:
        return "unknown"
    nat = nationality.upper()
    if nat in tags:
        return "eligible"
    if "NON_EEA" in tags and nat not in EEA:
        return "eligible"
    for tag, members in GROUPS.items():
        if tag in tags and nat in members:
            return "eligible"
    if tags & UNKNOWN_TAGS:
        return "unknown"
    return "not_eligible"


def level_match(s: dict) -> bool:
    wanted = set(config.profile().get("levels") or [])
    lv = set(s.get("levels") or [])
    return not wanted or not lv or bool(wanted & lv)


def field_match(s: dict) -> str:
    mine = [f.lower() for f in config.profile().get("fields") or []]
    theirs = [f.lower() for f in s.get("fields") or []]
    if not mine or not theirs:
        return "neutral"
    return "match" if any(a in b or b in a for a in mine for b in theirs) else "mismatch"


def priority_boost(s: dict) -> int:
    pc = config.profile().get("priority_countries") or {}
    hosts = s.get("host_countries") or []
    boosts = [pc[h] for h in hosts if h in pc]
    if boosts:
        return max(boosts)
    if any(h in ("ANY", "EU") for h in hosts) and pc:
        return min(pc.values())  # portable / multi-country awards can be used in a priority country
    return 0


def is_priority(s: dict) -> bool:
    pc = config.profile().get("priority_countries") or {}
    return any(h in pc for h in s.get("host_countries") or [])


def score(s: dict, status: str, elig: str, cov: float | None, t: date) -> float | None:
    if elig == "not_eligible" or not level_match(s) or s.get("funding_type") == "loan":
        return None
    if status in ("discontinued", "closed"):
        return None
    w = config.profile().get("scoring") or {}
    f = w.get("funding", {})
    ft = s.get("funding_type")
    if ft in ("full", "salaried"):
        pts = f.get(ft, 40)
    elif cov is None:
        pts = f.get("coverage_25", 14)
    elif cov >= 75:
        pts = f.get("coverage_75", 30)
    elif cov >= 50:
        pts = f.get("coverage_50", 22)
    elif cov >= 25:
        pts = f.get("coverage_25", 14)
    else:
        pts = f.get("coverage_low", 6)
    pts += w.get("eligible", 25) if elig == "eligible" else w.get("eligible_unknown", 10)
    pts += {"match": w.get("field_match", 15), "neutral": w.get("field_neutral", 8)}.get(field_match(s), 0)
    pts += priority_boost(s)
    dg = config.profile().get("digest") or {}
    if status == "closing_soon":
        pts += w.get("closing_soon", 10)
    if s.get("opens_on"):
        days = (date.fromisoformat(s["opens_on"]) - t).days
        if 0 <= days <= dg.get("opening_soon_days", 30):
            pts += w.get("opening_soon", 5)
    if s.get("last_verified_official"):
        pts += w.get("verified_official", 5)
    if status == "disputed":
        pts -= 15
    return float(pts)


def analyze(conn: sqlite3.Connection) -> dict:
    t = config.today()
    prof = config.profile()
    closing = (prof.get("digest") or {}).get("closing_soon_days", 14)
    counts: dict[str, int] = {}
    for s in db.rows(conn, "SELECT * FROM scholarships"):
        st = compute_status(s, t, closing)
        cov = coverage(s)
        elig = eligibility(s, prof.get("nationality"), prof.get("gender"))
        sc = score(s, st, elig, cov, t)
        old = s.get("status")
        if old in ("upcoming", "expected") and st in ACTIVE and not s.get("is_estimate"):
            db.add_event(conn, "opened", "scholarship", s["id"], f"{s['name']} is now open (deadline {s['deadline']})")
        db.update(conn, "scholarships", s["id"], {
            "status": st, "est_coverage_pct": cov, "award_eur": award_eur(s),
            "eligibility": elig, "level_match": level_match(s), "relevance_score": sc,
        })
        counts[st] = counts.get(st, 0) + 1
    conn.commit()
    return counts
