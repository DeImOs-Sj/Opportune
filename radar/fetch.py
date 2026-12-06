"""Polite fetching: robots.txt, per-domain rate limit, retries, change detection."""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from . import config, db
from .normalize import html_to_text, text_hash

log = logging.getLogger(__name__)


@dataclass
class FetchResult:
    source_id: str
    url: str
    ok: bool
    status: int | None = None
    html: str | None = None
    error: str | None = None


class DomainThrottle:
    def __init__(self, min_delay: float):
        self.min_delay = min_delay
        self.locks: dict[str, asyncio.Lock] = {}
        self.last: dict[str, float] = {}

    async def wait(self, host: str) -> asyncio.Lock:
        lock = self.locks.setdefault(host, asyncio.Lock())
        await lock.acquire()
        gap = time.monotonic() - self.last.get(host, 0)
        if gap < self.min_delay:
            await asyncio.sleep(self.min_delay - gap)
        return lock

    def done(self, host: str) -> None:
        self.last[host] = time.monotonic()
        self.locks[host].release()


class Robots:
    def __init__(self, client: httpx.AsyncClient, user_agent: str):
        self.client = client
        self.ua = user_agent
        self.cache: dict[str, RobotFileParser | None] = {}

    async def allowed(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.cache:
            parser = RobotFileParser()
            try:
                r = await self.client.get(f"{base}/robots.txt", timeout=15)
                if r.status_code >= 400:
                    self.cache[base] = None  # no robots.txt → allowed
                else:
                    parser.parse(r.text.splitlines())
                    self.cache[base] = parser
            except httpx.HTTPError:
                self.cache[base] = None
        rp = self.cache[base]
        return True if rp is None else rp.can_fetch(self.ua, url)


def is_due(src: dict, force: bool = False) -> bool:
    if force or not src.get("last_fetched"):
        return True
    last = datetime.fromisoformat(src["last_fetched"])
    age = datetime.now(timezone.utc) - last
    if src.get("frequency") == "weekly":
        return age >= timedelta(days=7) - timedelta(hours=2)
    return age >= timedelta(hours=20)


async def _fetch_http(client, throttle, robots, src) -> FetchResult:
    url = src["url"]
    host = urlparse(url).netloc
    if not await robots.allowed(url):
        return FetchResult(src["id"], url, False, error="disallowed by robots.txt")
    last_err = None
    for attempt in range(3):
        lock = await throttle.wait(host)
        try:
            r = await client.get(url)
            if r.status_code == 200:
                return FetchResult(src["id"], str(r.url), True, 200, r.text)
            last_err = f"HTTP {r.status_code}"
            if r.status_code in (403, 404, 410):
                return FetchResult(src["id"], url, False, r.status_code, error=last_err)
        except httpx.HTTPError as e:
            last_err = f"{type(e).__name__}: {e}"[:300]
        finally:
            throttle.done(host)
        await asyncio.sleep(2 ** attempt * 2)
    return FetchResult(src["id"], url, False, error=last_err)


async def _fetch_js(src, timeout_s: float, user_agent: str) -> FetchResult:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return FetchResult(src["id"], src["url"], False,
                           error="needs playwright: `uv sync --extra js && uv run playwright install chromium`")
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page(user_agent=user_agent)
            resp = await page.goto(src["url"], timeout=timeout_s * 1000, wait_until="networkidle")
            html = await page.content()
            await browser.close()
            status = resp.status if resp else None
            return FetchResult(src["id"], src["url"], status == 200, status, html,
                               None if status == 200 else f"HTTP {status}")
    except Exception as e:  # playwright raises many error types
        return FetchResult(src["id"], src["url"], False, error=f"{type(e).__name__}: {e}"[:300])


async def fetch_sources(sources: list[dict]) -> list[FetchResult]:
    cfg = config.profile().get("fetch", {})
    ua = cfg.get("user_agent", "ScholarshipRadar/0.1")
    timeout = float(cfg.get("timeout_seconds", 30))
    throttle = DomainThrottle(float(cfg.get("min_delay_seconds", 2)))
    sem = asyncio.Semaphore(int(cfg.get("concurrency", 6)))
    headers = {"User-Agent": ua, "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en"}
    async with httpx.AsyncClient(headers=headers, timeout=timeout, follow_redirects=True) as client:
        robots = Robots(client, ua)

        async def one(src):
            async with sem:
                if src.get("js"):
                    return await _fetch_js(src, timeout, ua)
                return await _fetch_http(client, throttle, robots, src)

        return await asyncio.gather(*(one(s) for s in sources))


def run(conn: sqlite3.Connection, only: list[str] | None = None, force: bool = False,
        limit: int | None = None) -> dict:
    """Fetch due sources, store a snapshot when the text changed, flag for extraction."""
    srcs = db.rows(conn, "SELECT * FROM sources WHERE active=1 ORDER BY kind DESC, id")
    if only:
        srcs = [s for s in srcs if s["id"] in only]
        force = True
    due = [s for s in srcs if is_due(s, force)]
    if limit:
        due = due[:limit]
    stats = {"due": len(due), "changed": 0, "unchanged": 0, "failed": 0}
    if not due:
        return stats

    results = asyncio.run(fetch_sources(due))
    now = config.now_iso()
    for res in results:
        src = next(s for s in due if s["id"] == res.source_id)
        if not res.ok:
            stats["failed"] += 1
            streak = (src.get("fail_streak") or 0) + 1
            db.update(conn, "sources", res.source_id, {
                "last_fetched": now, "last_status": "error", "last_error": res.error, "fail_streak": streak,
            })
            if streak == 3:
                db.add_event(conn, "source_broken", "source", res.source_id,
                             f"Source {res.source_id} failing 3 days in a row: {res.error}")
            log.warning("fetch failed %s: %s", res.source_id, res.error)
            continue
        text = html_to_text(res.html or "")
        h = text_hash(text)
        changed = h != src.get("last_hash")
        update = {"last_fetched": now, "last_status": "ok", "last_error": None, "fail_streak": 0}
        if changed:
            db.save_snapshot(conn, res.source_id, h, text)
            update.update({"last_hash": h, "needs_extract": 1})
            stats["changed"] += 1
        else:
            stats["unchanged"] += 1
        db.update(conn, "sources", res.source_id, update)
    conn.commit()
    return stats


def check(sources: list[dict]) -> list[FetchResult]:
    """Fetch without touching the DB (for `radar check-sources`)."""
    return asyncio.run(fetch_sources(sources))
