"""Job leads from the owner's Gmail job-alert mail (CA6 inbox source).

A deliberately small, honest parser: the *subject* becomes the lead title, the
first job-board/ATS link in the message becomes the URL, and a short text
snippet rides along for scoring. Company/location stay empty rather than being
guessed. Message ids are remembered so a re-run does not re-add the same leads.

Grounded 2026-12-07: the inbox is dominated by LinkedIn job alerts, with a few
direct ATS mails (Lever, SmartRecruiters).
"""
from __future__ import annotations

import base64
import json
import re
from typing import Any

from .. import paths
from . import ensure_root, root, store

#: Senders/subjects that carry job leads in the owner's inbox.
QUERY = ('in:inbox newer_than:60d (subject:(job OR jobs OR career OR hiring OR opportunity '
         'OR "job alert" OR "new roles" OR "recommended jobs") '
         'OR from:(jobalerts-noreply@linkedin.com OR jobs-noreply@linkedin.com '
         'OR job@linkedin.com OR no-reply@hire.lever.co OR notification@smartrecruiters.com))')

#: A link is kept only when its host is a job board or an ATS.
JOB_DOMAINS = ("linkedin.com", "indeed.com", "glassdoor.com", "wellfound.com", "angel.co",
               "greenhouse.io", "lever.co", "workable.com", "ashbyhq.com",
               "smartrecruiters.com", "myworkdayjobs.com", "workday.com", "recruitee.com",
               "teamtailor.com", "jobvite.com", "bamboohr.com")

#: Boards that also carry non-job links (profiles, feeds): require a job path.
_PATH_RULES = {
    "linkedin.com": ("/jobs/view/",),
    "indeed.com": ("/viewjob", "/rc/clk", "/jobs/", "/q-"),
}

SEEN_FILE = "inbox_seen.json"
MAX_SEEN = 2000

#: Turn the inbox source on in the daily run (``FREEDA_CAREER_EMAIL``, default off).
FLAG = "FREEDA_CAREER_EMAIL"


def enabled(env: dict[str, str] | None = None) -> bool:
    import os

    value = str((env if env is not None else os.environ).get(FLAG, "0")).strip().lower()
    return value not in ("", "0", "false", "no", "off")

_URL = re.compile(r"https?://[^\s)\]<>\"']+")
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def seen_path():
    return root() / SEEN_FILE


def _load_seen() -> set[str]:
    try:
        data = json.loads(seen_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return set(data) if isinstance(data, list) else set()


def _save_seen(seen: set[str]) -> None:
    ensure_root()
    paths.write_private(seen_path(), json.dumps(list(seen)[-MAX_SEEN:]) + "\n")


def _header(payload: dict, name: str) -> str:
    for header in payload.get("headers") or []:
        if str(header.get("name", "")).lower() == name.lower():
            return str(header.get("value") or "")
    return ""


def _decode(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data.encode("utf-8")).decode("utf-8", "ignore")
    except Exception:  # noqa: BLE001 - a bad MIME part is skipped
        return ""


def payload_text(payload: dict) -> str:
    body = (payload.get("body") or {}).get("data")
    text = _decode(body) if body else ""
    for part in payload.get("parts") or []:
        text += "\n" + payload_text(part)
    return text


def _clean(text: str) -> str:
    return _WS.sub(" ", _TAG.sub(" ", str(text or ""))).strip()


def job_links(text: str) -> list[str]:
    """The job-board/ATS links in a message, in order (job paths only)."""
    links = []
    for url in _URL.findall(str(text or "")):
        url = url.rstrip(".,)")
        host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0].lower()
        for domain in JOB_DOMAINS:
            if host == domain or host.endswith("." + domain):
                rules = _PATH_RULES.get(domain)
                if rules is None or any(rule in url.lower() for rule in rules):
                    links.append(url)
                break
    return links


_QUOTED = re.compile(r"[‘’'\"](.{4,160}?)[‘’'\"]")


def lead_title(subject: str) -> str:
    """The role name quoted in a job-alert subject, else the whole subject."""
    match = _QUOTED.search(str(subject or ""))
    return (match.group(1) if match else str(subject or "")).strip()[:200]


def _service():
    from freeda_app.integrations import gmail_client

    return gmail_client.build_service()


async def scan(*, service: Any = None, limit: int = 40) -> list[dict[str, Any]]:
    """New job leads from the inbox: one posting per unread match, de-duped by URL."""
    svc = service or _service()
    users = svc.users()
    listing = users.messages().list(
        userId="me", q=QUERY, maxResults=max(1, int(limit))).execute()
    seen = _load_seen()
    postings: list[dict[str, Any]] = []
    urls: set[str] = set()
    for message in listing.get("messages") or []:
        mid = message.get("id")
        if not mid or mid in seen:
            continue
        full = users.messages().get(userId="me", id=mid, format="full").execute()
        payload = full.get("payload") or {}
        subject = _header(payload, "Subject") or "(no subject)"
        body = payload_text(payload)
        seen.add(mid)
        links = job_links(body)
        if not links:
            continue
        canonical = store.canonical_url(links[0])
        if not canonical or canonical in urls:
            continue
        urls.add(canonical)
        body_text = _clean(body)[:1500]
        postings.append({
            "url": canonical,
            "title": lead_title(subject),
            "company": "",
            "location": "",
            "source": "email",
            "snippet": body_text,
            "description": body_text,
        })
    if seen:
        _save_seen(seen)
    return postings