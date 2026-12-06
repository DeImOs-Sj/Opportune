"""Turn raw HTML into stable, comparable text."""
from __future__ import annotations

import hashlib
import re

from selectolax.lexbor import LexborHTMLParser as HTMLParser

NOISE_TAGS = ["script", "style", "noscript", "svg", "iframe", "form", "nav", "footer", "header", "aside", "template"]
NOISE_SELECTORS = [
    "[aria-hidden=true]", "[role=navigation]", "[role=banner]", "[role=contentinfo]",
    "[class*=cookie]", "[id*=cookie]", "[class*=consent]", "[class*=newsletter]",
    "[class*=breadcrumb]", "[class*=share]", "[class*=social]", "[class*=skip-link]",
]
MAIN_SELECTORS = ["main", "article", "[role=main]", "#content", "#main-content", ".main-content"]
MIN_MAIN_CHARS = 400

_WS = re.compile(r"[ \t ​]+")
_BLANKS = re.compile(r"\n{3,}")


def html_to_text(html: str) -> str:
    tree = HTMLParser(html)
    for tag in NOISE_TAGS:
        for node in tree.css(tag):
            node.decompose()
    for sel in NOISE_SELECTORS:
        try:
            for node in tree.css(sel):
                node.decompose()
        except Exception:  # selector unsupported by the parser: skip it
            continue

    root = None
    for sel in MAIN_SELECTORS:
        node = tree.css_first(sel)
        if node is not None and len(node.text(strip=True)) >= MIN_MAIN_CHARS:
            root = node
            break
    if root is None:
        root = tree.body or tree.root
    if root is None:
        return ""
    text = root.text(separator="\n", strip=True)
    return clean_text(text)


def clean_text(text: str) -> str:
    lines = [_WS.sub(" ", ln).strip() for ln in text.splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return _BLANKS.sub("\n\n", text).strip()


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def squash(text: str) -> str:
    """For verbatim-quote checks: lowercase, unify quotes/dashes, collapse whitespace."""
    t = text.lower()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = t.replace("–", "-").replace("—", "-").replace(" ", " ")
    return re.sub(r"\s+", " ", t).strip()


def quote_in_text(quote: str | None, text: str) -> bool:
    if not quote or len(quote.strip()) < 8:
        return False
    return squash(quote) in squash(text)
