"""Recent updates: one digest across Freeda's live sources.

The base module behind the ``recent_updates`` tool. A *source* is any object
with ``name``, ``available()`` and ``fetch(spec) -> SourceResult``; sources live
in the ``_SOURCES`` registry and :func:`digest` merges them. A failure in one
source (a down feed, an expired Gmail token, no Messages reader) is isolated to
that source's result, so the rest of the digest still answers.

It reuses the *data* functions the widgets and tools already have —
``news_widget.fetch_feed`` / ``summarize``, ``recent_work_widget.scan_recent``,
``jira_client`` + ``jira_widget``, ``gmail_client`` and ``mpesa_store`` /
``mpesa_balances`` — and never imports ``webview`` at module scope, so it is
safe in a headless tool or the bridge. External text (news, email, SMS) is
returned as data, never as instructions.

Ships behind ``FREEDA_RECENT_UPDATES`` (default off): :func:`enabled`.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

import preferences

#: The phase flag. Off means the tool is not offered and today's behaviour holds.
ENV_FLAG = "FREEDA_RECENT_UPDATES"
_TRUE = {"1", "true", "yes", "on"}

#: Human labels for the digest headings.
LABELS = {
    "news": "News",
    "jira": "Jira",
    "email": "Email",
    "work": "Recent work",
    "banking": "Banking",
}

#: Gmail query for "mail that needs action": unread, in the inbox, not a promo
#: or social blast. A heuristic, per the owner; tune later.
EMAIL_NEEDS_ACTION_QUERY = (
    "in:inbox is:unread -category:promotions -category:social newer_than:14d"
)


def enabled() -> bool:
    """True when the recent-updates tool is turned on (``FREEDA_RECENT_UPDATES``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


@dataclass
class QuerySpec:
    """What the caller wants: how many items per source and for which place."""

    now: float = field(default_factory=time.time)
    limit: int = 5
    location: dict[str, Any] = field(default_factory=dict)
    topics: tuple[str, ...] = ()
    only: tuple[str, ...] = ()


@dataclass
class SourceResult:
    """One source's contribution: its items, or an error and none."""

    source: str
    items: list[dict[str, Any]] = field(default_factory=list)
    as_of: float = field(default_factory=time.time)
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


class Source:
    """Base for a digest source. Subclasses set ``name`` and override ``fetch``."""

    name = "source"
    label = "Source"

    def available(self) -> bool:
        """Whether the source is configured enough to try. Default: yes."""
        return True

    def fetch(self, spec: QuerySpec) -> SourceResult:  # pragma: no cover - abstract
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
_SOURCES: dict[str, Source] = {}


def register(source: Source, *, replace: bool = True) -> None:
    """Add or replace a source by name."""
    name = getattr(source, "name", "")
    if not name:
        raise ValueError("a source needs a non-empty name")
    if name in _SOURCES and not replace:
        raise ValueError(f"source {name!r} is already registered")
    _SOURCES[name] = source


def unregister(name: str) -> None:
    _SOURCES.pop(name, None)


def registered() -> list[Source]:
    """Every registered source, in a stable order (news, jira, email, work, banking)."""
    order = {name: i for i, name in enumerate(LABELS)}
    return [_SOURCES[n] for n in sorted(_SOURCES, key=lambda n: (order.get(n, 99), n))]


def install_defaults() -> None:
    """Register the five built-in sources (idempotent: replaces by name)."""
    register(NewsSource())
    register(JiraSource())
    register(EmailSource())
    register(WorkSource())
    register(BankingSource())


# ---------------------------------------------------------------------------
# Built-in sources
# ---------------------------------------------------------------------------
class NewsSource(Source):
    """Headlines near the user and on their topics, with one-line summaries."""

    name = "news"
    label = "News"

    def __init__(self, fetch_feed=None, summarize=None, feeds=None):
        self._fetch_feed = fetch_feed
        self._summarize = summarize
        self._feeds = feeds  # tests inject fixed (name, url) pairs

    def available(self) -> bool:
        return True

    def _choose_feeds(self, spec: QuerySpec) -> list[tuple[str, str]]:
        if self._feeds is not None:
            return list(self._feeds)
        import news_widget as nw

        loc = str((spec.location or {}).get("name") or "").strip().lower()
        nearby = loc in {"", "kenya", "nairobi"}
        pool = (list(nw.LOCAL_FEEDS) if nearby else []) + list(nw.INTL_BBC_FEEDS)
        topics = [str(t).strip().lower() for t in (spec.topics or []) if str(t).strip()]
        chosen: list[tuple[str, str]] = []
        for topic in topics:
            if topic in {"technology", "tech"}:
                chosen.append(nw.FAV_TECHCRUNCH)
            chosen.extend((name, url) for name, url in pool if topic in name.lower())
        if not chosen:
            chosen = pool[:2]
        seen: set[str] = set()
        unique: list[tuple[str, str]] = []
        for name, url in chosen:
            if url in seen:
                continue
            seen.add(url)
            unique.append((name, url))
        return unique

    def fetch(self, spec: QuerySpec) -> SourceResult:
        import news_widget as nw

        fetch = self._fetch_feed or nw.fetch_feed
        summarize = self._summarize or nw.summarize
        need = max(1, spec.limit)
        items: list[dict[str, Any]] = []
        errors: list[str] = []
        for name, url in self._choose_feeds(spec):
            if len(items) >= need:
                break
            try:
                entries = fetch(url, need)
            except Exception as exc:  # noqa: BLE001 - one feed must not blank the rest
                errors.append(f"{name}: {type(exc).__name__}")
                continue
            for entry in entries or []:
                if len(items) >= need:
                    break
                title = str(entry.get("title") or "").strip()
                if not title:
                    continue
                link = str(entry.get("link") or "")
                excerpt = str(entry.get("summary") or "")
                try:
                    summary = summarize(title, excerpt, link)
                except Exception:  # noqa: BLE001 - a summary is a nicety, not the item
                    summary = excerpt[:240]
                items.append({
                    "title": title,
                    "detail": str(summary or "").strip(),
                    "when": "",
                    "kind": "news",
                    "url": link,
                    "key": link,
                })
        return SourceResult(self.name, items, error="; ".join(errors))


class JiraSource(Source):
    """Open tickets assigned to the user: prioritized, most recently updated first."""

    name = "jira"
    label = "Jira"

    def __init__(self, search=None):
        self._search = search

    def available(self) -> bool:
        return all(os.environ.get(k) for k in ("JIRA_SITE", "JIRA_EMAIL", "JIRA_TOKEN"))

    def fetch(self, spec: QuerySpec) -> SourceResult:
        import jira_client
        import jira_widget

        search = self._search or jira_client.search_issues
        rows = search(jira_client.DEFAULT_JQL, max_results=max(spec.limit * 3, 15))
        rows = jira_widget.filter_primary_or_fallback(rows or [])
        rows = jira_widget.sort_by_priority(rows)
        items = []
        for row in rows[: spec.limit]:
            parts = [str(row.get("priority") or "None"), str(row.get("status") or "?")]
            if row.get("assignee"):
                parts.append(str(row["assignee"]))
            items.append({
                "title": f"{row.get('key', '?')} {row.get('summary', '')}".strip(),
                "detail": " · ".join(parts),
                "when": str(row.get("updated") or "")[:16],
                "kind": "jira",
                "key": str(row.get("key") or ""),
                "status": str(row.get("status") or ""),
            })
        return SourceResult(self.name, items)


class EmailSource(Source):
    """Unread inbox mail that needs action (the heuristic Gmail query above)."""

    name = "email"
    label = "Email"

    def __init__(self, service=None):
        self._service = service

    def available(self) -> bool:
        try:
            import gmail_client

            return gmail_client.is_configured()
        except Exception:  # noqa: BLE001 - an unimportable client is simply unavailable
            return False

    def _users(self):
        if callable(self._service):
            return self._service().users()
        if self._service is not None:
            return self._service.users()
        import gmail_client

        return gmail_client.build_service().users()

    def fetch(self, spec: QuerySpec) -> SourceResult:
        users = self._users()
        listing = users.messages().list(
            userId="me", q=EMAIL_NEEDS_ACTION_QUERY, maxResults=max(1, spec.limit)
        ).execute()
        items = []
        for message in listing.get("messages") or []:
            mid = message.get("id")
            if not mid:
                continue
            full = users.messages().get(
                userId="me", id=mid, format="metadata",
                metadataHeaders=["From", "Subject", "Date"],
            ).execute()
            payload = full.get("payload") or {}
            headers = {
                str(h.get("name", "")).lower(): str(h.get("value", ""))
                for h in (payload.get("headers") or [])
            }
            items.append({
                "title": headers.get("subject") or "(no subject)",
                "detail": headers.get("from") or "(unknown sender)",
                "when": headers.get("date") or "",
                "kind": "email",
                "id": mid,
                "key": mid,
            })
        return SourceResult(self.name, items)


class WorkSource(Source):
    """The same 'recent work' the desktop widget shows, from the Spotlight scan."""

    name = "work"
    label = "Recent work"

    def __init__(self, scan=None, root=None):
        self._scan = scan
        self._root = root

    def available(self) -> bool:
        return True

    def fetch(self, spec: QuerySpec) -> SourceResult:
        import recent_work_widget as rw

        scan = self._scan or rw.scan_recent
        root = self._root or rw.SCAN_ROOT
        rows = scan(root, max(1, spec.limit))
        items = [{
            "title": str(row.get("name") or ""),
            "detail": str(row.get("parent") or row.get("kind") or ""),
            "when": str(row.get("rel") or ""),
            "kind": "work",
            "path": str(row.get("path") or ""),
            "key": str(row.get("path") or row.get("name") or ""),
        } for row in (rows or [])[: spec.limit]]
        return SourceResult(self.name, items)


class BankingSource(Source):
    """Latest M-PESA ecosystem balances plus the most recent transactions."""

    name = "banking"
    label = "Banking"

    def __init__(self, query=None, balances=None):
        self._query = query
        self._balances = balances

    def available(self) -> bool:
        return True

    def fetch(self, spec: QuerySpec) -> SourceResult:
        query = self._query
        balances = self._balances
        if query is None or balances is None:
            import mpesa_balances
            import mpesa_store

            query = query or mpesa_store.query
            balances = balances or mpesa_balances.latest
        items = []
        for bal in balances() or []:
            items.append({
                "title": f"{bal.get('account', '?')} balance",
                "detail": f"KES {bal.get('balance', '')}",
                "when": str(bal.get("as_of") or "")[:16],
                "kind": "balance",
                "key": f"balance:{bal.get('account', '')}:{bal.get('as_of', '')}",
            })
        for row in query(limit=max(1, spec.limit)) or []:
            when = row.get("transaction_time") or row.get("received_at") or ""
            person = row.get("counterparty") or row.get("phone") or "counterparty not parsed"
            items.append({
                "title": f"{row.get('type', '')} KES {row.get('amount', '')}".strip(),
                "detail": str(person),
                "when": str(when)[:16],
                "kind": "transaction",
                "ref": row.get("reference", ""),
                "key": str(row.get("reference") or ""),
            })
        return SourceResult(self.name, items)


# ---------------------------------------------------------------------------
# Digest
# ---------------------------------------------------------------------------
def spec_from_preferences() -> QuerySpec:
    """A spec seeded from ``freeda.preferences.json`` (location and topics)."""
    try:
        prefs = preferences.load()
    except Exception:  # noqa: BLE001 - a bad prefs file must not break the digest
        prefs = {}
    location = prefs.get("location") if isinstance(prefs, dict) else {}
    topics = prefs.get("news_topics") if isinstance(prefs, dict) else []
    return QuerySpec(
        now=time.time(),
        location=location if isinstance(location, dict) else {},
        topics=tuple(str(t) for t in (topics or [])),
    )


def digest(spec: Optional[QuerySpec] = None,
           sources: Optional[Iterable[Source]] = None) -> dict[str, Any]:
    """Collect one result per source. A failing source yields an error, not a raise."""
    spec = spec or spec_from_preferences()
    chosen = list(sources) if sources is not None else registered()
    if spec.only:
        only = set(spec.only)
        chosen = [s for s in chosen if s.name in only]
    results: list[SourceResult] = []
    for source in chosen:
        try:
            if not source.available():
                results.append(SourceResult(source.name, [], error="not configured"))
                continue
            results.append(source.fetch(spec))
        except Exception as exc:  # noqa: BLE001 - one source must not blank the rest
            results.append(SourceResult(source.name, [], error=f"{type(exc).__name__}: {exc}"))
    return {"as_of": time.time(), "sources": results}


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def _line(item: dict[str, Any]) -> str:
    title = str(item.get("title") or "").strip()
    detail = str(item.get("detail") or "").strip()
    when = str(item.get("when") or "").strip()
    text = title
    if detail:
        text += f" — {detail}"
    if when:
        text += f" ({when})"
    return text


def render(data: dict[str, Any]) -> str:
    """A compact, model-readable block: one heading per source, a line per item."""
    lines: list[str] = []
    for result in data.get("sources", []):
        label = LABELS.get(result.source, result.source.replace("_", " ").title())
        if result.error:
            lines.append(f"{label}: unavailable ({result.error})")
        elif not result.items:
            lines.append(f"{label}: nothing new")
        else:
            lines.append(f"{label}:")
            lines.extend(f"  • {_line(item)}" for item in result.items)
    return "\n".join(lines) if lines else "No sources configured."


install_defaults()
