"""Phase 7 (§14): the on-demand memory snapshot and project chronicle.

All sessions and projects "at a glance", without stacked materialised layers
(C10). A snapshot is built from the reader's **active, non-tainted** facts and
**non-stale** summaries -- never a proposed, rejected or superseded row -- and
is cached with a TTL so a large corpus is not re-summarised each turn.

Three rules keep it honest:

* **Exact invalidation.** Each cache entry records the ids of the facts and
  summaries it was built from. :func:`invalidate` drops only the entries that
  referenced a changed id, and the write paths call it whenever a source fact is
  accepted, rejected or superseded, or a source summary goes stale. A **forget**
  is broader: it wipes the principal's whole cache (it is destructive and the
  blast radius is not always known by id).
* **Every hit re-checks liveness.** A hit is not served on the TTL alone: each
  recorded fact id must still be ``active`` and untainted, and each recorded
  summary id must still be non-stale and in scope. If any recorded id fails --
  or a new one has appeared since -- the call rebuilds or returns the pointer
  list rather than the stale body (:func:`_recorded_ids_live`).
* **Never block or leak.** A build is a cheap deterministic digest unless a
  ``summariser`` is supplied; a cache hit makes no call at all. When the ids
  change the cached text might still name something that was just removed, so
  that case returns a plain pointer list rather than the stale text. Scope
  filtering reuses :mod:`freeda_core.mem` (facts) and
  :func:`freeda_core.archive.summary_scopes` (summaries), so a non-owner's
  snapshot cannot contain owner-scoped material.

Writes go through ``paths.write_private`` (atomic temp file + ``os.replace``),
so a reader never sees a half-written file, and the read-modify-write is
serialised by a thread lock plus an advisory file lock so two processes cannot
lose each other's entry.
"""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Optional

from . import archive, compaction, mem, paths

#: Seconds a cached snapshot stays fresh (spec §14: default one hour).
DEFAULT_TTL = 3600.0
#: Cap on what is fed to a summariser or folded into a digest.
MAX_INPUT_CHARS = 24_000
#: How many active facts a snapshot reads before ranking.
FACT_FETCH_LIMIT = 1_000

_LOCK = threading.Lock()


def _ttl() -> int:
    try:
        return max(0, int(float(os.environ.get("FREEDA_SNAPSHOT_TTL", DEFAULT_TTL))))
    except (TypeError, ValueError):
        return int(DEFAULT_TTL)


def _input_cap() -> int:
    try:
        return max(500, int(os.environ.get("FREEDA_SNAPSHOT_INPUT_CHARS", MAX_INPUT_CHARS)))
    except (TypeError, ValueError):
        return MAX_INPUT_CHARS


def _cache_path(principal: str) -> Path:
    return paths.principal_root(principal) / "snapshots.json"


def _lock_path(principal: str) -> Path:
    return paths.principal_root(principal) / "snapshots.lock"


def _key(scope: str, project: str) -> str:
    return f"{str(scope or 'all')}|{str(project or '')}"


@contextmanager
def _guard(principal: str) -> Iterator[None]:
    """Serialise a read-modify-write of the cache across threads and processes.

    The thread lock covers threads in one process; an advisory ``flock`` covers
    separate processes (the bridge and a CLI). ``paths.write_private`` already
    makes each individual write atomic, so this only prevents *lost updates*.
    Falls back to the thread lock alone where ``fcntl`` is unavailable.
    """
    with _LOCK:
        handle = None
        try:
            import fcntl

            paths.ensure_private_dir(_lock_path(principal).parent)
            handle = open(_lock_path(principal), "a+")
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except Exception:  # noqa: BLE001 - the thread lock still applies
            if handle is not None:
                handle.close()
            handle = None
        try:
            yield
        finally:
            if handle is not None:
                try:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except Exception:  # noqa: BLE001
                    pass
                handle.close()


def _mutate(principal: str, fn: Callable[[dict[str, Any]], Any]) -> Any:
    """Load the cache, let ``fn`` change it in place, save atomically.

    ``fn`` returns ``(result, changed)``; the file is rewritten only when
    ``changed`` so a no-op invalidation does not churn the disk.
    """
    with _guard(principal):
        entries = _load_cache(principal)
        result, changed = fn(entries)
        if changed:
            _save_cache(principal, entries)
        return result


# --------------------------------------------------------------------------- cache io

def _load_cache(principal: str) -> dict[str, Any]:
    try:
        raw = _cache_path(principal).read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return {}
    entries = (data or {}).get("entries") if isinstance(data, dict) else None
    return dict(entries) if isinstance(entries, dict) else {}


def _save_cache(principal: str, entries: dict[str, Any]) -> None:
    payload = json.dumps({"version": 1, "entries": entries}, ensure_ascii=False)
    paths.write_private(_cache_path(principal), payload)


def invalidate(principal: str, *, fact_ids: Iterable[str] = (),
               summary_ids: Iterable[Any] = (), all_: bool = False) -> int:
    """Drop the cached snapshots that referenced any of these ids.

    Exact by construction: an entry is removed only when its recorded fact or
    summary ids intersect the changed ids, so a proposal that never entered a
    snapshot does not needlessly evict a good cache. Returns the count removed.
    """
    facts = {str(i) for i in fact_ids if i}
    summaries: set[int] = set()
    for i in summary_ids:
        try:
            summaries.add(int(i))
        except (TypeError, ValueError):
            continue
    if not (all_ or facts or summaries):
        return 0

    def _apply(entries: dict[str, Any]) -> tuple[int, bool]:
        removed = 0
        for key in list(entries):
            if all_:
                entries.pop(key)
                removed += 1
                continue
            entry = entries.get(key) or {}
            cached_facts = {str(i) for i in entry.get("fact_ids") or []}
            cached_summaries = set()
            for i in entry.get("summary_ids") or []:
                try:
                    cached_summaries.add(int(i))
                except (TypeError, ValueError):
                    continue
            if (facts and cached_facts & facts) or \
                    (summaries and cached_summaries & summaries):
                entries.pop(key)
                removed += 1
        return removed, bool(removed)

    return int(_mutate(principal, _apply))


# --------------------------------------------------------------------------- inputs

def _visible_facts(principal: str, *, scope: str, project: str) -> list[dict[str, Any]]:
    """Active, non-tainted facts the reader may see (already scope-filtered)."""
    kwargs: dict[str, Any] = {"statuses": ("active",), "include_tainted": False,
                              "k": FACT_FETCH_LIMIT}
    if scope == "project" and project:
        kwargs["scope"] = "project"
        kwargs["project"] = project
    try:
        return mem.search(principal, "", **kwargs)
    except Exception:  # noqa: BLE001 - a snapshot must never raise
        return []


def _visible_summaries(principal: str, *, project: str = "") -> list[dict[str, Any]]:
    """Non-stale summaries whose covered turns the reader may all see."""
    if not archive.archive_path(principal).exists():
        return []
    allowed = mem._allowed_scopes(principal)
    if allowed == ():
        return []
    scopes = archive.summary_scopes(principal)
    out: list[dict[str, Any]] = []
    for summary in archive.summaries_for(principal, ""):
        sid = int(summary["id"])
        if project and str(summary.get("session") or "") != project:
            continue
        covered = set(scopes.get(sid, []))
        if allowed is None:
            keep = True  # compatibility mode: no config means the owner
        else:
            keep = bool(covered) and covered <= set(allowed)
        if not keep:
            continue
        segment = str(summary.get("segment") or "")
        out.append({
            "id": sid,
            "session": str(summary.get("session") or ""),
            "segment": segment,
            "turn_from": int(summary.get("turn_from") or 0),
            "turn_to": int(summary.get("turn_to") or 0),
            "body": str(summary.get("body") or ""),
            "pointer": f"{summary.get('session', '')}#{Path(segment).stem}"
                       f"#{summary.get('turn_from')}-{summary.get('turn_to')}",
        })
    return out


def _live_fact_ids(principal: str, ids: Iterable[str]) -> set[str]:
    """The recorded fact ids that are still active, untainted and in scope.

    A direct status check, independent of the ranking path used to build the
    snapshot, so a fact that went stale/superseded/rejected after the build is
    caught even if the write hook was missed.
    """
    wanted = [str(i) for i in ids if i]
    if not wanted or not archive.archive_path(principal).exists():
        return set()
    scope_sql, params = mem._scope_clause(principal)
    placeholders = ",".join("?" for _ in wanted)
    where = [f"m.id IN ({placeholders})", "m.status='active'", "m.tainted=0"]
    if scope_sql:
        where.append(scope_sql.replace("AND ", "", 1))
    sql = "SELECT m.id AS id FROM facts m WHERE " + " AND ".join(where)
    try:
        with archive._connect(principal) as conn:
            rows = conn.execute(sql, list(wanted) + list(params)).fetchall()
    except Exception:  # noqa: BLE001 - a failed check means "rebuild"
        return set()
    return {str(r["id"]) for r in rows}


def _live_summary_ids(principal: str, ids: Iterable[Any]) -> set[int]:
    """The recorded summary ids that are still non-stale and in scope."""
    wanted: set[int] = set()
    for i in ids:
        try:
            wanted.add(int(i))
        except (TypeError, ValueError):
            continue
    if not wanted:
        return set()
    visible = {int(s["id"]) for s in _visible_summaries(principal)}
    return visible & wanted


def _recorded_ids_live(principal: str, fact_ids: Iterable[str],
                       summary_ids: Iterable[Any]) -> bool:
    """Whether every id an entry was built from is still live and in scope."""
    facts = {str(i) for i in fact_ids if i}
    if facts and _live_fact_ids(principal, facts) != facts:
        return False
    summaries = set()
    for i in summary_ids:
        try:
            summaries.add(int(i))
        except (TypeError, ValueError):
            return False
    if summaries and _live_summary_ids(principal, summaries) != summaries:
        return False
    return True


# --------------------------------------------------------------------------- generation

def _render_input(facts: list[dict[str, Any]],
                  summaries: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    if facts:
        parts.append("Active facts:\n" + "\n".join(
            f"- {' '.join(str(f.get('text') or '').split())}" for f in facts))
    if summaries:
        parts.append("Segment summaries:\n" + "\n".join(
            f"- ({s['pointer']}) {' '.join(str(s.get('body') or '').split())}"
            for s in summaries))
    return "\n\n".join(parts)


def _digest(facts: list[dict[str, Any]],
            summaries: list[dict[str, Any]]) -> str:
    """A deterministic overview used when no summariser is supplied."""
    lines: list[str] = []
    for fact in facts:
        text = " ".join(str(fact.get("text") or "").split())
        if text:
            lines.append(f"- {text}")
    for summary in summaries:
        body = " ".join(str(summary.get("body") or "").split())
        if body:
            lines.append(f"- ({summary['pointer']}) {body}")
    return "\n".join(lines) if lines else "No active memory yet."


def _tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4) if text else 0


def _build(principal: str, *, scope: str, project: str, provider: str,
           model: str, summariser: Optional[Callable[[str], str]]) -> dict[str, Any]:
    facts = _visible_facts(principal, scope=scope, project=project)
    summaries = _visible_summaries(
        principal, project=(project if scope == "project" else ""))
    cap = compaction.handover_cap(provider, model)
    text = ""
    if summariser is not None:
        try:
            raw = _render_input(facts, summaries)[:_input_cap()]
            text = str(summariser(raw) or "").strip()
        except Exception:  # noqa: BLE001 - fall back to the digest
            text = ""
    if not text:
        text = _digest(facts, summaries)
    text = text[:cap]
    return {
        "text": text,
        "fact_ids": [str(f["id"]) for f in facts],
        "summary_ids": [int(s["id"]) for s in summaries],
        "token_count": _tokens(text),
        "cap": cap,
    }


def _store(principal: str, *, scope: str, project: str, result: dict[str, Any],
           now: Optional[float] = None, mode: str = "build") -> dict[str, Any]:
    stamp = int(now if now is not None else time.time())
    entry = {
        "built": stamp,
        "expires": stamp + _ttl(),
        "text": result["text"],
        "fact_ids": list(result["fact_ids"]),
        "summary_ids": list(result["summary_ids"]),
        "token_count": int(result["token_count"]),
        "mode": mode,
    }

    def _apply(entries: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        entries[_key(scope, project)] = entry
        return entry, True

    return dict(_mutate(principal, _apply))


def _spawn_refresh(principal: str, *, scope: str, project: str, provider: str,
                   model: str, summariser: Optional[Callable[[str], str]]) -> None:
    """Rebuild a stale entry without blocking the caller."""
    def work() -> None:
        try:
            result = _build(principal, scope=scope, project=project,
                            provider=provider, model=model, summariser=summariser)
            _store(principal, scope=scope, project=project, result=result,
                   mode="refresh")
        except Exception:  # noqa: BLE001 - a refresh must never surface
            pass

    threading.Thread(target=work, name="freeda-snapshot-refresh",
                     daemon=True).start()


def _result(entry: dict[str, Any], *, mode: str, stale: bool,
            cached: bool) -> dict[str, Any]:
    return {
        "text": str(entry.get("text") or ""),
        "mode": mode,
        "stale": bool(stale),
        "cached": bool(cached),
        "built": int(entry.get("built") or 0),
        "expires": int(entry.get("expires") or 0),
        "token_count": int(entry.get("token_count") or 0),
        "fact_ids": list(entry.get("fact_ids") or []),
        "summary_ids": list(entry.get("summary_ids") or []),
        "cap": int(entry.get("cap") or 0),
    }


def _pointers(principal: str, facts: list[dict[str, Any]],
              summaries: list[dict[str, Any]], *, scope: str, project: str,
              provider: str, model: str) -> dict[str, Any]:
    """A safe stand-in used when a change makes the cached text unreliable."""
    lines = ["Snapshot invalidated by a memory change; refresh pending."]
    if facts:
        lines.append(f"{len(facts)} active fact(s).")
    for summary in summaries:
        lines.append(f"- {summary['pointer']}")
    text = "\n".join(lines)[:compaction.handover_cap(provider, model)]
    return {
        "text": text,
        "mode": "pointers",
        "stale": True,
        "cached": False,
        "built": 0,
        "expires": 0,
        "token_count": _tokens(text),
        "fact_ids": [str(f["id"]) for f in facts],
        "summary_ids": [int(s["id"]) for s in summaries],
        "cap": compaction.handover_cap(provider, model),
    }


# --------------------------------------------------------------------------- public API

def default_summariser() -> Optional[Callable[[str], str]]:
    """The summariser the snapshot tools use: the ``utility`` role, or ``None``.

    Phase 7 left the summariser injectable; the model registry now names the
    cheap role that fills it, so the snapshot, the compaction summaries and the
    extractor all agree on one model. ``None`` keeps the deterministic digest.
    """
    try:
        from . import models

        return models.utility_summariser()
    except Exception:  # noqa: BLE001 - a snapshot must never break on routing
        return None


def memory_snapshot(principal: str, *, scope: str = "all", project: str = "",
                    refresh: bool = False,
                    summariser: Optional[Callable[[str], str]] = None,
                    provider: str = "", model: str = "",
                    now: Optional[float] = None,
                    background: bool = False) -> dict[str, Any]:
    """The cached cross-session overview for one principal, scope and project.

    ``scope`` is ``all`` (every readable fact and summary) or ``project`` (one
    project, keyed with ``project``). A fresh cache hit returns immediately and
    calls no summariser; ``refresh=True`` forces a rebuild. Never raises and
    never returns a cached body that a later write has invalidated.
    """
    pid = str(principal or "owner")
    scope = str(scope or "all")
    project = str(project or "")
    run_project = project if scope == "project" else ""
    stamp = int(now if now is not None else time.time())

    facts = _visible_facts(pid, scope=scope, project=project)
    summaries = _visible_summaries(pid, project=run_project)
    current_facts = {str(f["id"]) for f in facts}
    current_summaries = {int(s["id"]) for s in summaries}

    with _LOCK:
        entry = _load_cache(pid).get(_key(scope, project))
    if entry is not None:
        cached_facts = {str(i) for i in entry.get("fact_ids") or []}
        cached_summaries = set()
        for i in entry.get("summary_ids") or []:
            try:
                cached_summaries.add(int(i))
            except (TypeError, ValueError):
                continue
        # Every hit re-checks liveness, not just the TTL: a recorded id that is
        # no longer active/non-stale (or a new id that has appeared) forces a
        # rebuild or the safe pointer list.
        live = _recorded_ids_live(pid, cached_facts, cached_summaries)
        ids_changed = (not live or cached_facts != current_facts
                       or cached_summaries != current_summaries)
        expired = stamp >= int(entry.get("expires") or 0)
        if not refresh:
            if ids_changed:
                # The cached body may still name removed content: never serve it.
                if background:
                    _spawn_refresh(pid, scope=scope, project=project,
                                   provider=provider, model=model,
                                   summariser=summariser)
                return _pointers(pid, facts, summaries, scope=scope,
                                 project=project, provider=provider, model=model)
            if not expired:
                return _result(entry, mode="cache", stale=False, cached=True)
            if background:
                _spawn_refresh(pid, scope=scope, project=project, provider=provider,
                               model=model, summariser=summariser)
            return _result(entry, mode="stale", stale=True, cached=True)

    result = _build(pid, scope=scope, project=project, provider=provider,
                    model=model, summariser=summariser)
    entry = _store(pid, scope=scope, project=project, result=result, now=stamp,
                   mode="refresh" if refresh else "build")
    return _result(entry, mode=("refresh" if refresh else "build"),
                   stale=False, cached=False)


def memory_chronicle(principal: str, *, project: str = "", refresh: bool = False,
                     summariser: Optional[Callable[[str], str]] = None,
                     provider: str = "", model: str = "",
                     now: Optional[float] = None,
                     background: bool = False) -> dict[str, Any]:
    """The project chronicle: a snapshot scoped to one project, same cache."""
    return memory_snapshot(principal, scope="project", project=project,
                           refresh=refresh, summariser=summariser, provider=provider,
                           model=model, now=now, background=background)


def is_fresh(principal: str, *, scope: str = "all", project: str = "",
             now: Optional[float] = None) -> bool:
    """True when an unexpired, un-invalidated snapshot is cached for the key."""
    pid = str(principal or "owner")
    scope = str(scope or "all")
    project = str(project or "")
    with _LOCK:
        entry = _load_cache(pid).get(_key(scope, project))
    if entry is None:
        return False
    stamp = int(now if now is not None else time.time())
    if stamp >= int(entry.get("expires") or 0):
        return False
    facts = _visible_facts(pid, scope=scope, project=project)
    summaries = _visible_summaries(
        pid, project=(project if scope == "project" else ""))
    cached_facts = {str(i) for i in entry.get("fact_ids") or []}
    cached_summaries = set()
    for i in entry.get("summary_ids") or []:
        try:
            cached_summaries.add(int(i))
        except (TypeError, ValueError):
            continue
    if not _recorded_ids_live(pid, cached_facts, cached_summaries):
        return False
    return (cached_facts == {str(f["id"]) for f in facts}
            and cached_summaries == {int(s["id"]) for s in summaries})
