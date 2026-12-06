from datetime import date

from radar import analyze, db, reconcile
from radar.extract.validate import clean_scholarship, date_mentioned
from radar.normalize import html_to_text, quote_in_text, text_hash
from radar.report import digest, export, ics

PAGE = """<html><body><nav>Home | About</nav><div class="cookie-banner">We use cookies</div>
<main><h1>Excellence Scholarships</h1>
<p>The Example Excellence Scholarship covers full tuition and living costs.</p>
<p>The deadline is 1 December 2026 at 23:59 CET.</p>
<p>Lorem ipsum dolor sit amet, consectetur adipiscing elit. """ + "More text. " * 60 + """</p>
</main><footer>© University</footer><script>var x=1</script></body></html>"""


# ── normalize ──
def test_html_to_text_strips_noise():
    text = html_to_text(PAGE)
    assert "deadline is 1 December 2026" in text
    assert "cookies" not in text and "Home | About" not in text and "var x" not in text


def test_hash_stable_under_whitespace_noise():
    assert text_hash(html_to_text(PAGE)) == text_hash(html_to_text(PAGE.replace("<p>", "<p>   \n ")))


def test_quote_matching_tolerates_typography():
    text = "Applications close on 1 February 2027 – 23:59 CET."
    assert quote_in_text("applications close on 1 February 2027 - 23:59 CET", text)
    assert not quote_in_text("Applications close on 1 March 2027", text)


# ── validation: hallucinated dates are dropped ──
def _raw(**kw):
    base = {"name": "Example Excellence Scholarship", "provider": "Example U", "provider_type": "university",
            "host_countries": ["NL"], "levels": ["master"], "fields": [], "funding_type": "full",
            "covers_tuition": "yes", "covers_stipend": "yes", "award_amount": 0, "award_currency": "",
            "award_period": "unknown", "eligible_nationalities": ["ALL"], "women_only": "no", "opens_on": "",
            "deadline": "2026-12-01", "deadline_tz": "CET", "date_precision": "day", "status_on_page": "open",
            "strings_attached": "", "stackable": "unknown", "official_url": "",
            "evidence_quote": "The deadline is 1 December 2026 at 23:59 CET.", "status_quote": ""}
    base.update(kw)
    return base


SRC = {"id": "test", "url": "https://example.edu/s", "kind": "official", "country": "NL", "refs": []}


def test_date_kept_when_quote_verbatim():
    rec = clean_scholarship(_raw(), html_to_text(PAGE), SRC)
    assert rec["deadline"] == "2026-12-01"


def test_date_dropped_when_quote_not_on_page():
    rec = clean_scholarship(_raw(evidence_quote="Deadline: 15 January 2027"), html_to_text(PAGE), SRC)
    assert rec["deadline"] is None


def test_date_dropped_when_quote_doesnt_mention_it():
    rec = clean_scholarship(_raw(deadline="2027-03-15"), html_to_text(PAGE), SRC)
    assert rec["deadline"] is None


def test_discontinued_needs_exact_sentence():
    rec = clean_scholarship(_raw(status_on_page="discontinued", status_quote="This scheme has ended."),
                            html_to_text(PAGE), SRC)
    assert rec["page_status"] == "unknown"


def test_date_mentioned():
    assert date_mentioned(date(2026, 8, 31), "31.08.2026 Selection in February 2027")
    assert not date_mentioned(date(2027, 3, 15), "Apply by 1 December 2026")


# ── analysis ──
def test_seeds_loaded(conn):
    n = conn.execute("SELECT COUNT(*) FROM scholarships").fetchone()[0]
    assert n > 60


def test_predict_rolls_past_deadline_forward(conn):
    analyze.predict(conn)
    daad = db.row_to_dict(conn.execute("SELECT * FROM scholarships WHERE id='daad-study'").fetchone())
    assert daad["deadline"] == "2027-08-31" and daad["is_estimate"] == 1
    assert "2026-08-31" in daad["estimate_basis"]


def test_daily_reseed_keeps_predictions_and_doesnt_repeat_events(conn):
    from radar import seed
    analyze.predict(conn)
    seed.load(conn)          # next day's run reloads seeds…
    analyze.predict(conn)    # …and predicts again
    daad = db.row_to_dict(conn.execute("SELECT * FROM scholarships WHERE id='daad-study'").fetchone())
    assert daad["deadline"] == "2027-08-31"
    closed = conn.execute("SELECT COUNT(*) FROM events WHERE kind='closed' AND entity_id='daad-study'").fetchone()[0]
    assert closed == 1


def test_discontinued_not_rolled_and_not_scored(conn):
    analyze.predict(conn)
    analyze.analyze(conn)
    ues = db.row_to_dict(conn.execute("SELECT * FROM scholarships WHERE id='utrecht-ues'").fetchone())
    assert ues["status"] == "discontinued" and ues["relevance_score"] is None


def test_status_closing_soon(conn):
    analyze.predict(conn)
    analyze.analyze(conn)
    singa = db.row_to_dict(conn.execute("SELECT * FROM scholarships WHERE id='singa'").fetchone())
    assert singa["status"] == "closing_soon"


def test_coverage_partial_one_time():
    s = {"funding_type": "partial", "award_amount": 5000, "award_currency": "EUR", "award_period": "one_time",
         "host_countries": ["NL"], "levels": ["master"]}
    cov = analyze.coverage(s)
    assert 5 < cov < 15  # €5k over a 1.5-year master in NL (~€33k/yr)


def test_loans_never_scored():
    s = {"funding_type": "loan", "levels": ["master"], "eligible_nationalities": ["ALL"], "host_countries": ["US"]}
    assert analyze.score(s, "open", "eligible", 0.0, date(2026, 11, 27)) is None


def test_eligibility_groups():
    s = {"eligible_nationalities": ["ASEAN"]}
    assert analyze.eligibility(s, "MY", None) == "eligible"
    assert analyze.eligibility(s, "IN", None) == "not_eligible"
    assert analyze.eligibility({"eligible_nationalities": ["NON_EEA"]}, "DE", None) == "not_eligible"
    assert analyze.eligibility({"eligible_nationalities": ["LISTED"]}, "IN", None) == "unknown"
    assert analyze.eligibility({"eligible_nationalities": ["ALL"], "gender": "female"}, "IN", "male") == "not_eligible"


def test_priority_country_ranks_higher(monkeypatch):
    from radar import config
    monkeypatch.setenv("RADAR_PROFILE_YAML", "priority_countries: {NL: 20}")
    config.profile.cache_clear()
    monkeypatch.setattr(config, "profile", config.profile)  # restored after the test
    base = {"funding_type": "full", "levels": ["master"], "eligible_nationalities": ["ALL"], "fields": []}
    t = date(2026, 11, 27)
    nl = analyze.score({**base, "host_countries": ["NL"]}, "open", "eligible", 100, t)
    kr = analyze.score({**base, "host_countries": ["KR"]}, "open", "eligible", 100, t)
    assert nl > kr
    monkeypatch.delenv("RADAR_PROFILE_YAML")
    config.profile.cache_clear()


# ── reconcile ──
def test_official_page_confirms_estimate(conn):
    cands = db.rows(conn, "SELECT * FROM scholarships")
    rec = clean_scholarship(_raw(name="Leiden University Excellence Scholarship (LExS)", provider="Leiden University",
                                 deadline="2027-02-01",
                                 evidence_quote="The deadline is 1 February 2027."),
                            "The deadline is 1 February 2027.", SRC | {"refs": ["leiden-lexs"]})
    result = reconcile.apply_scholarship(conn, rec, SRC | {"refs": ["leiden-lexs"]}, cands)
    assert result == "updated"
    row = db.row_to_dict(conn.execute("SELECT * FROM scholarships WHERE id='leiden-lexs'").fetchone())
    assert row["is_estimate"] == 0 and row["date_precision"] == "day" and row["last_verified_official"]
    kinds = [r[0] for r in conn.execute("SELECT kind FROM events")]
    assert "deadline_confirmed" in kinds


def test_aggregator_cannot_override_official(conn):
    cands = db.rows(conn, "SELECT * FROM scholarships")
    agg = {"id": "agg", "url": "https://agg.example/list", "kind": "aggregator", "country": "INT", "refs": []}
    off = SRC | {"refs": ["singa"]}
    text = "SINGA closes on 1 December 2026."
    rec = clean_scholarship(_raw(name="Singapore International Graduate Award (SINGA)", provider="A*STAR",
                                 deadline="2026-12-01", evidence_quote=text), text, off)
    reconcile.apply_scholarship(conn, rec, off, cands)
    text2 = "SINGA deadline 15 December 2026"
    rec2 = clean_scholarship(_raw(name="Singapore International Graduate Award (SINGA)", provider="A*STAR",
                                  deadline="2026-12-15", evidence_quote=text2), text2, agg)
    reconcile.apply_scholarship(conn, rec2, agg, cands)
    row = db.row_to_dict(conn.execute("SELECT * FROM scholarships WHERE id='singa'").fetchone())
    assert row["deadline"] == "2026-12-01"
    assert "aggregator" in (row["conflict_note"] or "")


def test_new_aggregator_find_adds_official_source(conn):
    cands = db.rows(conn, "SELECT * FROM scholarships")
    agg = {"id": "agg", "url": "https://agg.example/list", "kind": "aggregator", "country": "INT", "refs": []}
    text = "Brand New Fellowship: apply by 10 March 2027."
    rec = clean_scholarship(_raw(name="Brand New Fellowship", provider="New Foundation", deadline="2027-03-10",
                                 official_url="https://newfoundation.org/fellowship", evidence_quote=text), text, agg)
    assert reconcile.apply_scholarship(conn, rec, agg, cands) == "new"
    assert conn.execute("SELECT 1 FROM sources WHERE url='https://newfoundation.org/fellowship'").fetchone()


# ── reports ──
def test_reports_build(conn, tmp_path):
    analyze.predict(conn)
    analyze.analyze(conn)
    text, _ = digest.build(conn)
    assert "Closing in" in text and "SINGA" in text
    assert ics.build(conn, tmp_path / "c.ics") > 10
    assert "BEGIN:VEVENT" in (tmp_path / "c.ics").read_text()
    assert export.build(conn, tmp_path / "radar.json") > 60


def test_month_precision_counts_to_end_of_month():
    s = {"deadline": "2026-12-01", "date_precision": "month", "is_estimate": 1}
    assert analyze.effective_deadline(s) == date(2026, 12, 31)
    assert analyze.compute_status(s, date(2026, 11, 27), 14) == "expected"
    s_day = {"deadline": "2026-12-01", "date_precision": "day", "is_estimate": 1}
    assert analyze.compute_status(s_day, date(2026, 11, 27), 14) == "closing_soon"


# ── seats ──
def test_seats_need_a_quote_with_the_number():
    from radar.extract.validate import clean_seats
    page = "Each year, up to 1,000 scholarships are awarded to students from 160 countries."
    ok = clean_seats({"seats_count": 1000, "seats_quote": "up to 1,000 scholarships are awarded"}, page)
    assert ok == {"seats_count": 1000, "seats_quote": "up to 1,000 scholarships are awarded"}
    # number not in the quote, or quote not on the page → dropped
    assert clean_seats({"seats_count": 100, "seats_quote": "up to 1,000 scholarships are awarded"}, page) == {}
    assert clean_seats({"seats_count": 50, "seats_quote": "50 scholarships each year"}, page) == {}
    assert clean_seats({"seats_count": 0, "seats_quote": ""}, page) == {}


def test_seed_seats_loaded_and_exported(conn, tmp_path):
    import json
    row = conn.execute("SELECT seats_count, seats_label FROM scholarships WHERE id='gates-cambridge'").fetchone()
    assert row["seats_count"] == 75 and "75" in row["seats_label"]
    analyze.predict(conn)
    analyze.analyze(conn)
    export.build(conn, tmp_path / "radar.json")
    data = json.loads((tmp_path / "radar.json").read_text())
    gates = next(i for i in data["items"] if i["id"] == "gates-cambridge")
    assert gates["seats"]["count"] == 75 and gates["remind"] is True
    assert "score" not in gates and "priority" not in gates  # nothing from the owner's profile
    assert "NL" in data["nationality_groups"]["EEA"]
    assert data["reminders"]["days_before"][0] == 30


def test_scraped_seats_beat_seed(conn):
    from radar import seed
    conn.execute("UPDATE scholarships SET seats_count=90, seats_quote='90 scholarships' WHERE id='gates-cambridge'")
    seed.load(conn)
    assert conn.execute("SELECT seats_count FROM scholarships WHERE id='gates-cambridge'").fetchone()[0] == 90


def test_profile_local_overrides(tmp_path, monkeypatch):
    from radar import config
    monkeypatch.setenv("RADAR_PROFILE_YAML", "priority_countries: {JP: 9}\ndigest: {wildcards: 1}")
    config.profile.cache_clear()
    try:
        prof = config.profile()
        assert prof["priority_countries"] == {"JP": 9}
        assert prof["digest"]["wildcards"] == 1 and prof["digest"]["closing_soon_days"] == 14
    finally:
        monkeypatch.delenv("RADAR_PROFILE_YAML")
        config.profile.cache_clear()


def test_compact_keeps_text_only_for_pending_pages(conn):
    conn.execute("UPDATE sources SET needs_extract=0")
    sid_done, sid_pending = [r[0] for r in conn.execute("SELECT id FROM sources LIMIT 2")]
    conn.execute("UPDATE sources SET needs_extract=1 WHERE id=?", (sid_pending,))
    db.save_snapshot(conn, sid_done, "h1", "page text")
    db.save_snapshot(conn, sid_pending, "h2", "pending text")
    conn.commit()
    assert db.compact(conn) == 1
    assert db.latest_snapshot(conn, sid_done)["text"] == ""
    assert db.latest_snapshot(conn, sid_pending)["text"] == "pending text"
