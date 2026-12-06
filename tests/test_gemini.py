"""Gemini provider: response handling and error mapping, with the SDK client mocked."""
import json
from types import SimpleNamespace

import pytest
from google.genai import errors

from radar import db, pipeline
from radar.extract import llm

SRC = {"id": "t", "url": "https://example.edu/s", "kind": "official", "country": "NL", "refs": []}
PAYLOAD = {"scholarships": [{
    "name": "Example Excellence Scholarship", "provider": "Example U", "provider_type": "university",
    "host_countries": ["NL"], "levels": ["master"], "fields": [], "funding_type": "full",
    "covers_tuition": "yes", "covers_stipend": "yes", "award_amount": 0, "award_currency": "",
    "award_period": "unknown", "eligible_nationalities": ["ALL"], "women_only": "no", "opens_on": "",
    "deadline": "2027-02-01", "deadline_tz": "CET", "date_precision": "day", "status_on_page": "open",
    "strings_attached": "", "stackable": "unknown", "official_url": "",
    "evidence_quote": "Apply before 1 February 2027.", "status_quote": ""}], "intakes": []}


class FakeModels:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "config": config})
        b = self.behaviour
        if isinstance(b, Exception):
            raise b
        text, reason = b
        return SimpleNamespace(text=text, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name=reason))])


@pytest.fixture
def fake(monkeypatch):
    def install(behaviour):
        client = SimpleNamespace(models=FakeModels(behaviour))
        monkeypatch.setattr(llm, "_gemini_client", client)
        monkeypatch.setattr(llm.time, "sleep", lambda s: None)
        return client
    return install


def test_gemini_parses_structured_json(fake):
    client = fake((json.dumps(PAYLOAD), "STOP"))
    out = llm.extract(SRC, "Apply before 1 February 2027.", [])
    assert out["scholarships"][0]["deadline"] == "2027-02-01"
    call = client.models.calls[0]
    assert call["model"] == "gemini-3.8-flash"
    assert call["config"].response_json_schema == llm.OUTPUT_SCHEMA
    assert call["config"].thinking_config.thinking_level.name == "LOW"


def test_gemini_truncated_output_skipped(fake):
    fake(('{"scholarships": [', "MAX_TOKENS"))
    assert llm.extract(SRC, "text", []) is None


def test_gemini_bad_key_stops_run(fake):
    fake(errors.ClientError(401, {"error": {"code": 401, "message": "API key not valid", "status": "UNAUTHENTICATED"}}))
    with pytest.raises(llm.LLMConfigError):
        llm.extract(SRC, "text", [])


def test_gemini_missing_key(monkeypatch):
    monkeypatch.setattr(llm, "_gemini_client", None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(llm.LLMConfigError):
        llm.extract(SRC, "text", [])


def test_pipeline_end_to_end_with_gemini(conn, fake):
    """Changed page → Gemini → verified quote → new scholarship in the DB."""
    fake((json.dumps(PAYLOAD), "STOP"))
    db.upsert(conn, "sources", {"id": "t", "url": SRC["url"], "kind": "official", "country": "NL",
                                "refs": [], "js": False, "frequency": "daily", "active": 1, "needs_extract": 1,
                                "last_hash": "x"})
    db.save_snapshot(conn, "t", "x", "Example Excellence Scholarship. Apply before 1 February 2027.")
    stats = pipeline.extract_pending(conn, only=["t"])
    assert stats["new"] == 1
    row = conn.execute("SELECT deadline, source_tier FROM scholarships WHERE name='Example Excellence Scholarship'").fetchone()
    assert tuple(row) == ("2027-02-01", "official")


def test_gemini_network_error_skips_page_not_run(fake):
    client = fake(ConnectionError("connection refused"))
    assert llm.extract(SRC, "text", []) is None
    assert len(client.models.calls) == 3  # retried, then gave up on this page only
