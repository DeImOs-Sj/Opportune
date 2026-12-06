from __future__ import annotations

import os
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(os.environ.get("RADAR_HOME", Path(__file__).resolve().parent.parent))
SEEDS = ROOT / "seeds"
DATA = ROOT / "data"
WEB = ROOT / "web"
DATA_JSON = WEB / "data" / "radar.json"   # read by the Next.js site
CALENDAR = WEB / "public" / "calendar.ics"
REPORTS = ROOT / "reports"
DB_PATH = Path(os.environ.get("RADAR_DB", DATA / "radar.db"))

COUNTRY_NAMES = {
    "NL": "Netherlands", "US": "USA", "GB": "UK", "SG": "Singapore", "JP": "Japan",
    "MY": "Malaysia", "AE": "UAE", "DE": "Germany", "SE": "Sweden", "CH": "Switzerland",
    "FR": "France", "HU": "Hungary", "TR": "Türkiye", "KR": "South Korea", "CN": "China",
    "HK": "Hong Kong", "SA": "Saudi Arabia", "IE": "Ireland", "IT": "Italy", "AU": "Australia",
    "CA": "Canada", "TH": "Thailand", "EU": "Europe (multi-country)", "ANY": "Anywhere (portable)",
    "INT": "International",
}
FLAGS = {
    "NL": "🇳🇱", "US": "🇺🇸", "GB": "🇬🇧", "SG": "🇸🇬", "JP": "🇯🇵", "MY": "🇲🇾", "AE": "🇦🇪",
    "DE": "🇩🇪", "SE": "🇸🇪", "CH": "🇨🇭", "FR": "🇫🇷", "HU": "🇭🇺", "TR": "🇹🇷", "KR": "🇰🇷",
    "CN": "🇨🇳", "HK": "🇭🇰", "SA": "🇸🇦", "IE": "🇮🇪", "IT": "🇮🇹", "AU": "🇦🇺", "CA": "🇨🇦",
    "TH": "🇹🇭", "EU": "🇪🇺", "ANY": "🌍", "INT": "🌍",
}


def load_yaml(name: str) -> Any:
    with open(SEEDS / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        # priority_countries is a list you choose, not a patch: replace it whole.
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "priority_countries":
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@lru_cache(maxsize=1)
def profile() -> dict:
    """seeds/profile.yaml (shared defaults), then your private overrides on top:
    profile.local.yaml in the project root (git-ignored), then the RADAR_PROFILE_YAML
    environment variable (YAML text; set it as a GitHub Actions secret for scheduled runs)."""
    prof = load_yaml("profile.yaml") or {}
    local = Path(os.environ.get("RADAR_PROFILE_LOCAL", ROOT / "profile.local.yaml"))
    if local.exists():
        prof = _merge(prof, yaml.safe_load(local.read_text(encoding="utf-8")) or {})
    env = os.environ.get("RADAR_PROFILE_YAML", "").strip()
    if env:
        prof = _merge(prof, yaml.safe_load(env) or {})
    return prof


@lru_cache(maxsize=1)
def costs() -> dict:
    return load_yaml("costs.yaml") or {}


def today() -> date:
    """Overridable for tests / backfills with RADAR_TODAY=YYYY-MM-DD."""
    override = os.environ.get("RADAR_TODAY")
    return date.fromisoformat(override) if override else date.today()


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def country_label(code: str | None) -> str:
    if not code:
        return "?"
    return f"{FLAGS.get(code, '')} {COUNTRY_NAMES.get(code, code)}".strip()
