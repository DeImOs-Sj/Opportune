"""radar: command-line entry point.

  radar run              full daily pipeline (seed → fetch → extract → predict → score → reports)
  radar fetch            fetch due sources, detect changes
  radar extract          run LLM (Gemini) extraction on changed pages
  radar digest           build (and optionally send) the digest
  radar check-sources    verify every source URL responds
  radar list             quick table of opportunities
"""
from __future__ import annotations

import logging
import sys

import typer

from . import analyze, config, db, fetch, pipeline, seed
from .report import digest, export, ics, notify
from .report.fmt import fmt_date, money_label

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Scholarship Radar")


def _setup(verbose: bool) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    # Emoji in output: make sure Windows consoles / pipes don't choke.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def _reports(conn) -> None:
    n_ics = ics.build(conn, config.CALENDAR)
    n_items = export.build(conn, config.DATA_JSON)
    typer.echo(f"reports: site data ({n_items} items) → web/data/radar.json, calendar ({n_ics} events) → web/public/calendar.ics")


def _digest(conn, send: bool, mark: bool) -> None:
    """mark=True records this digest as delivered, so tomorrow's 'new'/'changes' start from now."""
    text, _ = digest.build(conn)
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    path = config.REPORTS / f"digest-{config.today().isoformat()}.md"
    path.write_text(text, encoding="utf-8")
    typer.echo(f"digest → {path}")
    if send:
        channel = notify.send(text)
        typer.echo(f"digest sent via {channel}" if channel != "none" else "notify.channel is 'none': not sent")
    else:
        typer.echo("\n" + text)
    if mark or send:
        digest.mark_sent(conn)


@app.command()
def init(verbose: bool = typer.Option(False, "-v")) -> None:
    """Create the database and load seeds/*.yaml."""
    _setup(verbose)
    with db.connect() as conn:
        typer.echo(f"seeded: {seed.load(conn)}")


@app.command("fetch")
def fetch_cmd(source: list[str] = typer.Option(None, "--source", "-s", help="only these source ids"),
              all_: bool = typer.Option(False, "--all", help="ignore schedules, fetch everything"),
              limit: int = typer.Option(None, help="max sources this run"),
              verbose: bool = typer.Option(False, "-v")) -> None:
    """Fetch due sources and store snapshots of pages that changed."""
    _setup(verbose)
    with db.connect() as conn:
        typer.echo(f"fetch: {fetch.run(conn, only=source, force=all_, limit=limit)}")


@app.command("extract")
def extract_cmd(source: list[str] = typer.Option(None, "--source", "-s"),
                force: bool = typer.Option(False, help="re-extract even unchanged pages"),
                verbose: bool = typer.Option(False, "-v")) -> None:
    """Run LLM (Gemini by default) extraction on pages that changed."""
    _setup(verbose)
    with db.connect() as conn:
        typer.echo(f"extract: {pipeline.extract_pending(conn, only=source, force=force)}")
        analyze.predict(conn)
        typer.echo(f"status: {analyze.analyze(conn)}")


@app.command()
def run(send: bool = typer.Option(False, "--send", help="deliver the digest via notify.channel"),
        no_fetch: bool = typer.Option(False, "--no-fetch", help="skip fetching (re-score + report only)"),
        verbose: bool = typer.Option(False, "-v")) -> None:
    """The daily job: seed → fetch → extract → predict → score → reports → digest."""
    _setup(verbose)
    with db.connect() as conn:
        typer.echo(f"seed: {seed.load(conn)}")
        if not no_fetch:
            typer.echo(f"fetch: {fetch.run(conn)}")
            typer.echo(f"extract: {pipeline.extract_pending(conn)}")
        typer.echo(f"predicted (rolled forward): {analyze.predict(conn)}")
        typer.echo(f"status: {analyze.analyze(conn)}")
        _reports(conn)
        _digest(conn, send, mark=True)
        db.compact(conn)


@app.command("digest")
def digest_cmd(send: bool = typer.Option(False, "--send"), verbose: bool = typer.Option(False, "-v")) -> None:
    """Rebuild reports and preview (or send) today's digest. Preview doesn't advance the 'since' marker."""
    _setup(verbose)
    with db.connect() as conn:
        analyze.predict(conn)
        analyze.analyze(conn)
        _reports(conn)
        _digest(conn, send, mark=False)


@app.command("check-sources")
def check_sources(verbose: bool = typer.Option(False, "-v")) -> None:
    """Fetch every source in seeds/sources.yaml once and report which URLs work."""
    _setup(verbose)
    srcs = [s for s in config.load_yaml("sources.yaml") if s.get("enabled") is not False]
    skipped = [s for s in config.load_yaml("sources.yaml") if s.get("enabled") is False]
    results = fetch.check([{**s, "js": s.get("js", False)} for s in srcs])
    for s in skipped:
        typer.echo(f"⏸  {s['id']:28} disabled: {s.get('why', '')}")
    bad = 0
    for r in sorted(results, key=lambda r: r.ok):
        mark = "✅" if r.ok else "❌"
        extra = f"{len(r.html or ''):>7} bytes" if r.ok else r.error
        if not r.ok:
            bad += 1
        typer.echo(f"{mark} {r.source_id:28} {extra}  {r.url if not r.ok else ''}")
    typer.echo(f"\n{len(results) - bad}/{len(results)} sources OK")


@app.command("list")
def list_cmd(country: str = typer.Option(None, "--country", "-c", help="ISO code, e.g. NL"),
             funding: str = typer.Option(None, "--funding", "-f", help="full | partial | ..."),
             mine: bool = typer.Option(True, help="only items matching your profile")) -> None:
    """Print opportunities sorted by relevance."""
    with db.connect() as conn:
        rows = db.rows(conn, "SELECT * FROM scholarships")
    if country:
        rows = [s for s in rows if country.upper() in (s.get("host_countries") or [])]
    if funding:
        rows = [s for s in rows if s.get("funding_type") == funding]
    if mine:
        rows = [s for s in rows if s.get("relevance_score") is not None]
    rows.sort(key=lambda s: (-(s.get("relevance_score") or -1), s.get("deadline") or "9"))
    for s in rows:
        sc = "" if s.get("relevance_score") is None else f"{s['relevance_score']:>4.0f}"
        dl = fmt_date(s.get("deadline"), s.get("date_precision"), bool(s.get("is_estimate")))
        hosts = ",".join(s.get("host_countries") or [])
        typer.echo(f"{sc:>4}  {s.get('status') or '':12} {dl:24} {hosts:10} {s['name'][:60]:60} {money_label(s)}")
    typer.echo(f"\n{len(rows)} rows")


if __name__ == "__main__":
    app()
