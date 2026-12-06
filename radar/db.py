from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS universities (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, country TEXT, city TEXT,
  tier TEXT, rank_order INTEGER, website TEXT, notes TEXT
);

CREATE TABLE IF NOT EXISTS scholarships (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL, provider TEXT, provider_type TEXT, university_id TEXT,
  host_countries TEXT, levels TEXT, fields TEXT,
  funding_type TEXT, covers TEXT,
  award_amount REAL, award_currency TEXT, award_period TEXT, award_eur REAL,
  est_coverage_pct REAL, stackable INTEGER, strings_attached TEXT,
  eligible_nationalities TEXT, gender TEXT,
  opens_on TEXT, deadline TEXT, deadline_tz TEXT, date_precision TEXT DEFAULT 'day',
  is_estimate INTEGER DEFAULT 0, estimate_basis TEXT, recurring INTEGER DEFAULT 1,
  status TEXT, status_override TEXT, eligibility TEXT, level_match INTEGER,
  relevance_score REAL,
  official_url TEXT, source_tier TEXT, source_id TEXT, evidence_quote TEXT,
  last_verified_official TEXT, conflict_note TEXT,
  notes TEXT, origin TEXT, first_seen TEXT, updated_at TEXT,
  seats_count INTEGER, seats_label TEXT, seats_source TEXT, seats_unofficial INTEGER DEFAULT 0,
  seats_quote TEXT
);

CREATE TABLE IF NOT EXISTS intakes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  university_id TEXT, university_name TEXT, level TEXT, term TEXT,
  app_opens TEXT, app_deadline TEXT, is_estimate INTEGER DEFAULT 0,
  source_id TEXT, evidence_quote TEXT, last_verified TEXT,
  UNIQUE (university_name, level, term)
);

CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY, url TEXT NOT NULL, kind TEXT, country TEXT, refs TEXT,
  js INTEGER DEFAULT 0, frequency TEXT DEFAULT 'daily',
  last_hash TEXT, last_fetched TEXT, last_status TEXT, last_error TEXT,
  fail_streak INTEGER DEFAULT 0, needs_extract INTEGER DEFAULT 0, active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id TEXT, fetched_at TEXT, hash TEXT, text TEXT
);
CREATE INDEX IF NOT EXISTS idx_snapshots_source ON snapshots(source_id, id);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT, kind TEXT, entity TEXT, entity_id TEXT, summary TEXT,
  before TEXT, after TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_at ON events(at);
"""

# Columns added after the first release: (table, column, type). Older databases get them on connect.
MIGRATIONS = [
    ("scholarships", "seats_count", "INTEGER"),
    ("scholarships", "seats_label", "TEXT"),
    ("scholarships", "seats_source", "TEXT"),
    ("scholarships", "seats_unofficial", "INTEGER DEFAULT 0"),
    ("scholarships", "seats_quote", "TEXT"),
]

JSON_COLUMNS = {"host_countries", "levels", "fields", "covers", "eligible_nationalities", "refs"}
SNAPSHOTS_KEPT = 10


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, kind in MIGRATIONS:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    conn.commit()


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for k in JSON_COLUMNS & d.keys():
        if d[k]:
            try:
                d[k] = json.loads(d[k])
            except (TypeError, json.JSONDecodeError):
                pass
        else:
            d[k] = [] if k != "covers" else {}
    return d


def rows(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    return [row_to_dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]


def encode(value: Any) -> Any:
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, bool):
        return int(value)
    return value


def upsert(conn: sqlite3.Connection, table: str, data: dict, key: str = "id") -> None:
    cols = list(data.keys())
    placeholders = ", ".join("?" for _ in cols)
    updates = ", ".join(f"{c}=excluded.{c}" for c in cols if c != key)
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
    sql += f" ON CONFLICT({key}) DO UPDATE SET {updates}" if updates else f" ON CONFLICT({key}) DO NOTHING"
    conn.execute(sql, [encode(data[c]) for c in cols])


def update(conn: sqlite3.Connection, table: str, key_value: str, data: dict, key: str = "id") -> None:
    if not data:
        return
    sets = ", ".join(f"{c}=?" for c in data)
    conn.execute(f"UPDATE {table} SET {sets} WHERE {key}=?", [encode(v) for v in data.values()] + [key_value])


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def add_event(conn: sqlite3.Connection, kind: str, entity: str, entity_id: str, summary: str,
              before: Any = None, after: Any = None) -> None:
    conn.execute(
        "INSERT INTO events(at, kind, entity, entity_id, summary, before, after) VALUES (?,?,?,?,?,?,?)",
        (config.now_iso(), kind, entity, entity_id, summary, encode(before), encode(after)),
    )


def save_snapshot(conn: sqlite3.Connection, source_id: str, text_hash: str, text: str) -> None:
    conn.execute(
        "INSERT INTO snapshots(source_id, fetched_at, hash, text) VALUES (?,?,?,?)",
        (source_id, config.now_iso(), text_hash, text),
    )
    conn.execute(
        """DELETE FROM snapshots WHERE source_id=? AND id NOT IN (
             SELECT id FROM snapshots WHERE source_id=? ORDER BY id DESC LIMIT ?)""",
        (source_id, source_id, SNAPSHOTS_KEPT),
    )


def latest_snapshot(conn: sqlite3.Connection, source_id: str) -> dict | None:
    return row_to_dict(conn.execute(
        "SELECT * FROM snapshots WHERE source_id=? ORDER BY id DESC LIMIT 1", (source_id,)
    ).fetchone())


def compact(conn: sqlite3.Connection) -> int:
    """Drop the stored page text once a page has been extracted.

    Change detection only needs sources.last_hash, so the database that gets committed to
    a public repository holds hashes and extracted facts, not copies of other people's pages.
    Text is kept for pages still waiting for extraction (e.g. after an API error)."""
    n = conn.execute(
        "UPDATE snapshots SET text='' WHERE text != '' AND source_id IN (SELECT id FROM sources WHERE needs_extract=0)"
    ).rowcount
    conn.commit()
    conn.execute("VACUUM")
    return n
