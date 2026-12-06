"""Extract structured scholarship/intake data from page text with an LLM.

Provider is set in seeds/profile.yaml (`llm.provider`): gemini (default) or anthropic.
Only runs on pages whose text changed since the last fetch. Every extracted date must
come with a verbatim quote from the page; dates without a matching quote are dropped
(see validate.py), which keeps hallucinated deadlines out of the database.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from .. import config

log = logging.getLogger(__name__)

DEFAULT_MODELS = {"gemini": "gemini-3.8-flash", "anthropic": "claude-opus-5-5"}


class LLMConfigError(Exception):
    """Missing/invalid credentials or an unusable provider setup. Stops the extraction run."""


LEVELS = ["bachelor", "master", "phd"]
FUNDING = ["full", "full_tuition", "partial", "salaried", "loan"]
PROVIDER_TYPES = ["university", "government", "ngo_foundation", "multilateral", "corporate"]
PERIODS = ["one_time", "per_year", "per_month", "pct_tuition", "unknown"]
TRI = ["yes", "no", "unknown"]
PAGE_STATUS = ["open", "closed", "upcoming", "discontinued", "unknown"]

# Strict JSON schema with no nullable unions: unknown values are "" / 0 / "unknown".
_S = {"type": "string"}
SCHOLARSHIP_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "name": _S,
        "provider": _S,
        "provider_type": {"type": "string", "enum": PROVIDER_TYPES},
        "host_countries": {"type": "array", "items": _S},
        "levels": {"type": "array", "items": {"type": "string", "enum": LEVELS}},
        "fields": {"type": "array", "items": _S},
        "funding_type": {"type": "string", "enum": FUNDING},
        "covers_tuition": {"type": "string", "enum": TRI},
        "covers_stipend": {"type": "string", "enum": TRI},
        "award_amount": {"type": "number"},
        "award_currency": _S,
        "award_period": {"type": "string", "enum": PERIODS},
        "eligible_nationalities": {"type": "array", "items": _S},
        "women_only": {"type": "string", "enum": TRI},
        "opens_on": _S,
        "deadline": _S,
        "deadline_tz": _S,
        "date_precision": {"type": "string", "enum": ["day", "month"]},
        "status_on_page": {"type": "string", "enum": PAGE_STATUS},
        "strings_attached": _S,
        "stackable": {"type": "string", "enum": TRI},
        "official_url": _S,
        "evidence_quote": _S,
        "status_quote": _S,
        "seats_count": {"type": "integer"},
        "seats_quote": _S,
    },
    "required": [
        "name", "provider", "provider_type", "host_countries", "levels", "fields", "funding_type",
        "covers_tuition", "covers_stipend", "award_amount", "award_currency", "award_period",
        "eligible_nationalities", "women_only", "opens_on", "deadline", "deadline_tz",
        "date_precision", "status_on_page", "strings_attached", "stackable", "official_url",
        "evidence_quote", "status_quote", "seats_count", "seats_quote",
    ],
}
INTAKE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "university_name": _S,
        "level": {"type": "string", "enum": LEVELS},
        "term": _S,
        "app_opens": _S,
        "app_deadline": _S,
        "evidence_quote": _S,
    },
    "required": ["university_name", "level", "term", "app_opens", "app_deadline", "evidence_quote"],
}
OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "scholarships": {"type": "array", "items": SCHOLARSHIP_SCHEMA},
        "intakes": {"type": "array", "items": INTAKE_SCHEMA},
    },
    "required": ["scholarships", "intakes"],
}

SYSTEM_PROMPT = """You extract scholarship and admission-deadline facts from the text of one web page, for a student who tracks funding for study abroad.

Extract only what the page itself states. Leave a field empty ("" / 0 / "unknown" / []) when the page doesn't say it; the database fills gaps from other sources, so a blank is better than a guess.

Scholarships:
- One entry per distinct funding opportunity the page describes (a listing page may have many). Skip passing mentions with no details.
- funding_type: "full" = tuition and living costs; "full_tuition" = tuition only; "partial" = any smaller amount or a percentage; "salaried" = paid PhD/research employment; "loan" = anything that must be repaid, even partly.
- host_countries: ISO 3166 alpha-2 codes where you study (UK = GB). Use "EU" for multi-country European programmes, "ANY" for awards you can take to any university.
- eligible_nationalities: ISO codes, or one of ALL, NON_EEA, EEA, ASEAN, AFRICA, ARAB, DEVELOPING, COMMONWEALTH, LISTED (LISTED = a specific list the page names or links to).
- Dates as YYYY-MM-DD. If the page gives only a month, use the 1st and set date_precision to "month". Deadlines are for the upcoming cycle; ignore dates of cycles that have clearly ended unless they are the only dates given.
- evidence_quote: copy, character for character, the sentence from the page that states the deadline (or opening date). It must appear verbatim in the page text. If no date is stated, leave it "".
- status_on_page: "discontinued" only if the page explicitly says the scheme ended or will no longer be offered; "closed" if this cycle's applications are closed. Put the exact sentence in status_quote.
- seats_count: how many of these awards are given per year or per intake, only when the page states a number (e.g. "up to 100 scholarships each year" → 100). 0 if not stated. Copy the sentence that states it, character for character, into seats_quote.
- award_amount: the number only (e.g. 5000). award_period "pct_tuition" means award_amount is a percentage of tuition.

Intakes: only for university admissions pages that state application windows (e.g. "Applications for September 2027 close 1 February 2027"). Same date and quote rules."""


def build_user_message(source: dict, text: str, known_names: list[str]) -> str:
    today = config.today().isoformat()
    known = "\n".join(f"- {n}" for n in known_names) or "(none)"
    return (
        f"Today is {today}.\n"
        f"Source URL: {source['url']}\n"
        f"Source type: {source.get('kind', 'official')} (official = the organisation's own page; aggregator = a listing site)\n"
        f"Host country hint: {source.get('country') or 'unknown'}\n\n"
        f"Scholarships already in the database that this page may describe (reuse these exact names when it is the same scheme):\n{known}\n\n"
        f"<page_text>\n{text}\n</page_text>"
    )



_last_call = 0.0


def _pace(llm_cfg: dict) -> None:
    """Optional spacing between calls (useful on Gemini's free tier rate limits)."""
    global _last_call
    gap = float(llm_cfg.get("min_seconds_between_calls", 0) or 0)
    wait = _last_call + gap - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


# ───────────── Gemini ─────────────
_gemini_client = None


def _gemini():
    global _gemini_client
    if _gemini_client is None:
        from google import genai
        try:
            _gemini_client = genai.Client()  # reads GEMINI_API_KEY (or GOOGLE_API_KEY)
        except ValueError as e:
            raise LLMConfigError(f"Gemini: {e} Set GEMINI_API_KEY.") from e
    return _gemini_client


def _extract_gemini(source: dict, user_msg: str, llm_cfg: dict) -> str | None:
    from google.genai import errors, types

    model = llm_cfg.get("model") or DEFAULT_MODELS["gemini"]
    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_json_schema=OUTPUT_SCHEMA,
        max_output_tokens=16000,
        temperature=0,
    )
    level = (llm_cfg.get("thinking") or "").lower()
    if level:
        cfg.thinking_config = types.ThinkingConfig(thinking_level=level.upper())

    client = _gemini()
    for attempt in range(3):
        try:
            resp = client.models.generate_content(model=model, contents=user_msg, config=cfg)
            break
        except errors.ClientError as e:
            if e.code in (401, 403):
                raise LLMConfigError(f"Gemini rejected the API key ({e.code}): {e.message}") from e
            if e.code == 404:
                raise LLMConfigError(f"Gemini model '{model}' not found: set llm.model in profile.yaml") from e
            if e.code == 429 and attempt < 2:
                log.warning("Gemini rate limit; waiting 60s (set llm.min_seconds_between_calls to avoid this)")
                time.sleep(60)
                continue
            log.error("Gemini error %s extracting %s: %s", e.code, source["id"], e.message)
            return None
        except errors.ServerError as e:
            if attempt < 2:
                time.sleep(10 * (attempt + 1))
                continue
            log.error("Gemini server error %s extracting %s: %s", e.code, source["id"], e.message)
            return None
        except errors.APIError as e:
            log.error("Gemini error extracting %s: %s", source["id"], e)
            return None
        except Exception as e:  # transport errors (connection reset, timeout, DNS) from the SDK's HTTP layer
            if attempt < 2:
                time.sleep(10 * (attempt + 1))
                continue
            log.error("network error extracting %s: %s: %s", source["id"], type(e).__name__, e)
            return None
    else:
        return None

    cand = (resp.candidates or [None])[0]
    reason = getattr(getattr(cand, "finish_reason", None), "name", None)
    if reason == "MAX_TOKENS":
        log.warning("extraction for %s hit max_output_tokens; skipping (output would be truncated)", source["id"])
        return None
    if reason and reason not in ("STOP", "FINISH_REASON_UNSPECIFIED"):
        log.warning("Gemini stopped extracting %s: %s", source["id"], reason)
        return None
    return resp.text


# ───────────── Anthropic (optional: `uv sync --extra claude`) ─────────────
def _extract_anthropic(source: dict, user_msg: str, llm_cfg: dict) -> str | None:
    try:
        import anthropic
    except ImportError as e:
        raise LLMConfigError("provider 'anthropic' needs `uv sync --extra claude`") from e
    model = llm_cfg.get("model") or DEFAULT_MODELS["anthropic"]
    try:
        client = anthropic.Anthropic()
        request = dict(
            model=model, max_tokens=16000, system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_msg}],
            output_config={"effort": llm_cfg.get("effort", "low"),
                           "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        )
        if model in ("claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5"):
            # Server-side refusal fallback: a declined request is retried on a fallback model.
            response = client.beta.messages.create(
                **request, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        else:
            response = client.messages.create(**request)
    except (anthropic.AuthenticationError, TypeError) as e:
        raise LLMConfigError(f"Claude credentials missing or invalid: {e}") from e
    except anthropic.RateLimitError as e:
        log.error("rate limited extracting %s: %s", source["id"], e.message)
        return None
    except anthropic.APIStatusError as e:
        log.error("API error %s extracting %s: %s", e.status_code, source["id"], e.message)
        return None
    except anthropic.APIConnectionError as e:
        log.error("network error extracting %s: %s", source["id"], e)
        return None
    if response.stop_reason in ("refusal", "max_tokens"):
        log.warning("extraction of %s stopped: %s", source["id"], response.stop_reason)
        return None
    return next((b.text for b in response.content if b.type == "text"), None)


PROVIDERS = {"gemini": _extract_gemini, "anthropic": _extract_anthropic}


def extract(source: dict, text: str, known_names: list[str]) -> dict[str, Any] | None:
    """Return {"scholarships": [...], "intakes": [...]}, or None if this page failed.

    Raises LLMConfigError when the provider can't be used at all (e.g. no API key)."""
    llm_cfg = config.profile().get("llm", {})
    provider = llm_cfg.get("provider", "gemini")
    if provider not in PROVIDERS:
        raise LLMConfigError(f"unknown llm.provider '{provider}' (use: {', '.join(PROVIDERS)})")
    max_chars = int(llm_cfg.get("max_page_chars", 150000))
    if len(text) > max_chars:
        log.warning("page %s is %d chars; extracting from the first %d only", source["id"], len(text), max_chars)
        text = text[:max_chars]

    _pace(llm_cfg)
    out = PROVIDERS[provider](source, build_user_message(source, text, known_names), llm_cfg)
    if not out:
        return None
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        log.error("invalid JSON from extraction of %s", source["id"])
        return None
    if not isinstance(data, dict):
        return None
    data.setdefault("scholarships", [])
    data.setdefault("intakes", [])
    return data
