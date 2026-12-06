"""Shared formatting helpers for digest, calendar and dashboard."""
from __future__ import annotations

from datetime import date

from .. import config

FUNDING_LABEL = {
    "full": "Fully funded", "salaried": "Salaried (paid position)", "full_tuition": "Full tuition",
    "partial": "Partial", "loan": "Loan",
}
STATUS_LABEL = {
    "open": "Open", "closing_soon": "Closing soon", "upcoming": "Opens soon", "expected": "Expected",
    "rolling": "Rolling / per intake", "closed": "Closed", "discontinued": "Discontinued",
    "disputed": "Disputed",
}
ELIG_LABEL = {"eligible": "✅ eligible", "unknown": "❔ check eligibility", "not_eligible": "⛔ not eligible"}


def fmt_date(iso: str | None, precision: str | None = "day", estimate: bool = False) -> str:
    if not iso:
        return "dates not announced"
    d = date.fromisoformat(iso)
    s = d.strftime("%b %Y") if precision == "month" else d.strftime("%-d %b %Y")
    if precision == "month" or estimate:
        s = "~" + s
    return s + (" (est.)" if estimate else "")


def days_left(iso: str | None, precision: str | None = "day") -> int | None:
    """Exact countdown only when the day is known; month-level estimates get none."""
    if not iso or precision == "month":
        return None
    return (date.fromisoformat(iso) - config.today()).days


def hosts_label(s: dict) -> str:
    return ", ".join(config.country_label(h) for h in s.get("host_countries") or []) or "?"


def money_label(s: dict) -> str:
    ft = s.get("funding_type")
    if ft in ("full", "salaried"):
        return FUNDING_LABEL[ft]
    amt, cur, per = s.get("award_amount"), s.get("award_currency"), s.get("award_period")
    if per == "pct_tuition" and amt:
        base = f"from {amt:g}% of tuition"
    elif amt:
        per_txt = {"one_time": " one-time", "per_year": "/yr", "per_month": "/month"}.get(per, "")
        base = f"{cur or ''} {amt:,.0f}{per_txt}".strip()
    else:
        base = "amount not stated"
    cov = s.get("est_coverage_pct")
    label = FUNDING_LABEL.get(ft, ft or "?")
    return f"{label}: {base}" + (f" (≈{cov:.0f}% of costs)" if cov is not None and ft != "loan" else "")
