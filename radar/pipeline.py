"""Extraction step: changed snapshots → LLM (Gemini by default) → validation → reconcile."""
from __future__ import annotations

import logging
import sqlite3

from . import config, db, reconcile
from .extract import llm
from .extract.validate import clean_intake, clean_scholarship

log = logging.getLogger(__name__)


def _known_names(conn: sqlite3.Connection, source: dict) -> list[str]:
    refs = source.get("refs") or []
    names = []
    if refs:
        q = ",".join("?" for _ in refs)
        names = [r["name"] for r in conn.execute(f"SELECT name FROM scholarships WHERE id IN ({q})", refs)]
    if source.get("country") and source["country"] not in ("INT",):
        names += [r["name"] for r in conn.execute(
            "SELECT name FROM scholarships WHERE host_countries LIKE ? LIMIT 40", (f'%"{source["country"]}"%',))]
    return sorted(set(names))


def extract_pending(conn: sqlite3.Connection, only: list[str] | None = None, force: bool = False) -> dict:
    stats = {"pages": 0, "new": 0, "updated": 0, "unchanged": 0, "intakes": 0, "failed": 0, "skipped": 0}
    if not config.profile().get("llm", {}).get("enabled", True):
        stats["skipped"] = conn.execute("SELECT COUNT(*) FROM sources WHERE needs_extract=1").fetchone()[0]
        return stats

    sql = "SELECT * FROM sources WHERE active=1 AND needs_extract=1"
    if force:
        sql = "SELECT * FROM sources WHERE active=1 AND last_hash IS NOT NULL"
    sources = db.rows(conn, sql)
    if only:
        sources = [s for s in sources if s["id"] in only]

    candidates = db.rows(conn, "SELECT * FROM scholarships")
    universities = db.rows(conn, "SELECT id, name FROM universities")
    for i, src in enumerate(sources):
        snap = db.latest_snapshot(conn, src["id"])
        if not snap or not snap["text"].strip():
            continue
        try:
            out = llm.extract(src, snap["text"], _known_names(conn, src))
        except llm.LLMConfigError as e:
            # Per-page API errors are handled inside llm.extract; this is a setup problem
            # (usually a missing API key), so stop and keep the pages queued.
            log.error("%s Changed pages stay queued and are extracted on the next run.", e)
            stats["skipped"] = len(sources) - i
            stats["auth_error"] = 1
            break
        stats["pages"] += 1
        if out is None:
            stats["failed"] += 1
            continue
        for raw in out.get("scholarships", []):
            rec = clean_scholarship(raw, snap["text"], src)
            if rec:
                stats[reconcile.apply_scholarship(conn, rec, src, candidates)] += 1
        for raw in out.get("intakes", []):
            rec = clean_intake(raw, snap["text"], src)
            if rec:
                reconcile.apply_intake(conn, rec, universities)
                stats["intakes"] += 1
        db.update(conn, "sources", src["id"], {"needs_extract": 0})
        conn.commit()
    return stats
