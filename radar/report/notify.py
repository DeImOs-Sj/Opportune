"""Deliver the digest via Telegram or email. Secrets come from environment variables."""
from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

import httpx

from .. import config

log = logging.getLogger(__name__)
TELEGRAM_LIMIT = 4000


def _chunks(text: str, limit: int) -> list[str]:
    parts, cur = [], ""
    for line in text.splitlines(keepends=True):
        if len(cur) + len(line) > limit and cur:
            parts.append(cur)
            cur = ""
        cur += line
    if cur:
        parts.append(cur)
    return parts


def _telegram_text(md: str) -> str:
    # Telegram's legacy Markdown dislikes ** and #; send clean plain text instead.
    out = []
    for line in md.splitlines():
        line = line.replace("**", "")
        if line.startswith("#"):
            line = line.lstrip("#").strip().upper() if line.startswith("## ") else line.lstrip("#").strip()
        out.append(line)
    return "\n".join(out)


def send_telegram(text: str) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to send via Telegram")
    for part in _chunks(_telegram_text(text), TELEGRAM_LIMIT):
        r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       data={"chat_id": chat, "text": part, "disable_web_page_preview": "true"}, timeout=30)
        r.raise_for_status()


def send_email(text: str, subject: str) -> None:
    need = ["SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "DIGEST_TO"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"Set {', '.join(missing)} to send via email")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = os.environ["DIGEST_TO"]
    msg.set_content(text)
    port = int(os.environ.get("SMTP_PORT", "587"))
    with smtplib.SMTP(os.environ["SMTP_HOST"], port, timeout=30) as s:
        s.starttls()
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        s.send_message(msg)


def send(text: str) -> str:
    channel = (config.profile().get("notify") or {}).get("channel", "none")
    if channel == "telegram":
        send_telegram(text)
    elif channel == "email":
        send_email(text, f"Scholarship Radar — {config.today():%d %b %Y}")
    return channel
