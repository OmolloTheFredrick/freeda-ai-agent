"""Session index for Freeda's PyClaw transcripts.

Every conversation is a JSONL transcript in PyClaw's session directory
(``~/.pyclaw/sessions/freeda-<provider>.jsonl``).  Those files carry no
human-readable name, and starting a new session rotates the live file aside as
``freeda-<provider>.jsonl.<stamp>.bak``, so this module keeps a Freeda-owned
index at ``~/.freeda/sessions.json`` mapping the stable session id found in the
file header to a generated title and timestamps.

The index is keyed by session id rather than filename so titles survive the
rotation rename and any manual move.

Public surface:
    list_sessions(principal, include_hidden)  -> rows for the workspace sidebar
    open_session(name)              -> a transcript grouped for display
    session_path(name)              -> resolved Path for a sidebar row
    ensure_title(path, client)      -> name a session from its first prompt
    set_title(name, title)          -> manual rename

The Phase 3 fields (kind, visibility, principal, segments, ...) live in the
title index; :mod:`freeda_core.session_model` defines them and the back-fill.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from freeda_core import inject, session_model

INDEX_PATH = Path(
    os.environ.get("FREEDA_SESSIONS_INDEX")
    or (Path.home() / ".freeda" / "sessions.json")
)

#: ``freeda-mlx.jsonl`` and its rotated form ``freeda-mlx.jsonl.1699999999.bak``
SESSION_RE = re.compile(r"^freeda-(?P<provider>[^.]+)\.jsonl(?P<rotated>\.\d+\.bak)?$")
DATE_RE = re.compile(r"^\d{8}-\d{6}$")

#: Longest tool output kept for display (the model still sees the whole file).
MAX_RESULT_CHARS = 4000
#: How many transcript items the workspace will render in one go.
MAX_ITEMS = 160

FILLER_RE = re.compile(
    r"^(?:hi|hey|hello|yo|ok|okay|so|well|please|pls|can you|could you|would you|"
    r"i want you to|i need you to|i want to|i'd like to|help me|let's|lets)"
    r"\b[\s,:-]*",
    re.IGNORECASE,
)
REFUSAL_RE = re.compile(r"\b(i cannot|i can't|i'm sorry|i am sorry|as an ai)\b", re.IGNORECASE)
GREETING_RE = re.compile(
    r"^(?:hi|hey|hello|yo|sup|greetings|good\s+(?:morning|afternoon|evening))\b",
    re.IGNORECASE,
)

_index_lock = threading.Lock()


# ---------------------------------------------------------------------------
# agent.py access (loaded by path, same as local_qwen_client does)
# ---------------------------------------------------------------------------
def _agent() -> Any:
    from freeda_app.runtime.local_qwen_client import _agent as loader

    return loader()


def session_dir() -> Path:
    return Path(_agent().SESSION_DIR)


# ---------------------------------------------------------------------------
# reading transcripts
# ---------------------------------------------------------------------------
def _entries(path: Path) -> list[dict[str, Any]]:
    """Parse a JSONL transcript, skipping unreadable lines."""
    out: list[dict[str, Any]] = []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def _content_text(content: Any) -> str:
    """Flatten a message ``content`` (string or block list) into text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
                elif block.get("type") == "json" and block.get("json") is not None:
                    parts.append(json.dumps(block["json"], indent=2, ensure_ascii=False))
            elif block is not None:
                parts.append(str(block))
        return "\n".join(parts)
    return "" if content is None else str(content)


def _provider_of(name: str) -> str:
    match = SESSION_RE.match(name)
    provider = match.group("provider") if match else ""
    if not provider:
        return "unknown"
    # `freeda-20261020-020038.jsonl` are timestamped files from the pyclaw CLI.
    return "pyclaw" if DATE_RE.match(provider) else provider


def describe(path: Path, entries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Summarize one transcript file without loading it into a session."""
    path = Path(path)
    entries = _entries(path) if entries is None else entries
    sid = ""
    users: list[str] = []
    assistant = 0
    tools = 0
    for entry in entries:
        kind = entry.get("type")
        if kind == "session":
            sid = str(entry.get("id") or sid)
        elif kind == "message":
            message = entry.get("message") or {}
            role = message.get("role")
            if role == "user":
                users.append(inject.request(_without_attachments(
                    _content_text(message.get("content")))))
            elif role == "assistant":
                assistant += 1
            elif role == "tool":
                tools += 1
    try:
        updated = path.stat().st_mtime
    except OSError:
        updated = time.time()
    prompt = next((u.strip() for u in users if u and u.strip()), "")
    return {
        "name": path.name,
        "id": sid,
        "provider": _provider_of(path.name),
        "turns": len(users),
        "assistant": assistant,
        "tools": tools,
        "updated": updated,
        "first_prompt": prompt,
        "prompts": [u.strip() for u in users if u and u.strip()][:3],
        "empty": not prompt,
    }


def session_path(name: str) -> Path:
    """Resolve a sidebar row name to a path inside the session directory."""
    return session_dir() / Path(str(name)).name


# ---------------------------------------------------------------------------
# the title index
# ---------------------------------------------------------------------------
def _load_index() -> dict[str, Any]:
    try:
        with open(INDEX_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_index(data: dict[str, Any]) -> None:
    with _index_lock:
        try:
            INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = INDEX_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
            tmp.replace(INDEX_PATH)
        except OSError as exc:
            print(f"[freeda] could not write {INDEX_PATH}: {exc}", flush=True)


def record(session_id: str) -> dict[str, Any]:
    return _load_index().get(session_id or "", {}) or {}


def set_title(session_id: str, title: str, **extra: Any) -> None:
    if not session_id:
        return
    data = _load_index()
    current = data.get(session_id) or {}
    current.update({"title": title, "updated": time.time(), **extra})
    current.setdefault("created", time.time())
    data[session_id] = current
    _save_index(data)


def set_context(session_id: str, context: dict[str, Any]) -> None:
    """Store the last turn's context usage for a session.

    Kept on the same index entry as the title so reopening a chat can restore
    the Context window gauge to what the transcript actually last used.
    """
    if not session_id or not isinstance(context, dict) or not context:
        return
    data = _load_index()
    current = data.get(session_id) or {}
    current["context"] = context
    current.setdefault("created", time.time())
    current["updated"] = time.time()
    data[session_id] = current
    _save_index(data)


def patch(session_id: str, **fields: Any) -> dict[str, Any]:
    """Merge ``fields`` into one index entry and save; return the new entry.

    Phase 5 uses this to record segments, the active segment, compaction
    records, pinned items and the pending hand-over. The index is written with
    the atomic temp-file + ``os.replace`` pattern, so a crash mid-write leaves
    the previous entry intact.
    """
    if not session_id:
        return {}
    data = _load_index()
    current = data.get(session_id) or {}
    current.update(fields)
    current.setdefault("created", time.time())
    current["updated"] = time.time()
    data[session_id] = current
    _save_index(data)
    return current


def transcript_turns(path: Path) -> list[dict[str, Any]]:
    """The ``{role, content, ts}`` turns of a PyClaw transcript, oldest first.

    Only ``message`` journal records are returned; tool and system records are
    skipped, matching the archive's journal-aware ingestion.
    """
    out: list[dict[str, Any]] = []
    for entry in _entries(Path(path)):
        if entry.get("type") != "message":
            continue
        message = entry.get("message") or {}
        role = str(message.get("role") or "")
        if role not in {"user", "assistant", "tool"}:
            continue
        text = _content_text(message.get("content")).strip()
        if not text:
            continue
        out.append({"role": role, "content": text,
                    "ts": float(entry.get("ts") or entry.get("timestamp") or 0.0)})
    return out


# ---------------------------------------------------------------------------
# naming
# ---------------------------------------------------------------------------
def heuristic_title(prompt: str) -> str:
    """Cheap fallback name: the gist of the first prompt, trimmed."""
    text = " ".join(str(prompt or "").split())
    stripped = text
    for _ in range(3):  # "Hey, can you ..." -> "Hey" then "can you"
        nxt = FILLER_RE.sub("", stripped).strip(" ?!.,:;-\"'")
        if nxt == stripped or not nxt:
            break
        stripped = nxt
    text = stripped or text
    if len(text) > 48:
        cut = text[:48].rsplit(" ", 1)[0] or text[:48]
        text = cut.rstrip(" ,;:-") + "\u2026"
    if not text:
        return "Untitled session"
    return text[:1].upper() + text[1:]


def clean_title(raw: str) -> str:
    """Sanitize a model-supplied title; ``""`` means "unusable"."""
    text = " ".join(str(raw or "").split())
    text = re.sub(r"^(?:title|session title)\s*[:\-]\s*", "", text, flags=re.IGNORECASE)
    text = text.strip().strip("\"'`*#").strip()
    text = re.sub(r"[.!?;:,]+$", "", text).strip()
    if not text or REFUSAL_RE.search(text):
        return ""
    if len(text) > 80:
        text = (text[:80].rsplit(" ", 1)[0] or text[:80]).rstrip(" ,;:-")
    return text


def ensure_title(path: Path, client: Any = None, force: bool = False) -> str:
    """Return the stored title for ``path``, generating one if needed.

    ``client`` is a :class:`local_qwen_client.LocalLMClient`; when given, the
    first prompt is summarized by the active model (falling back to
    :func:`heuristic_title` if the model is unavailable).  Without a client the
    heuristic is used directly.
    """
    info = describe(path)
    if not info["id"] or not info["first_prompt"]:
        return ""
    stored = record(info["id"])
    if stored.get("title") and not force:
        return str(stored["title"])

    title = ""
    if client is not None:
        # "Hi?" alone names nothing useful; give the model the opening
        # exchange when the first prompt is too short to summarize.
        prompts = [p for p in info.get("prompts") or [] if p]
        context = info["first_prompt"]
        if (len(context) < 24 and len(prompts) > 1
                and GREETING_RE.match(context)):
            context = "\n".join(prompts[:3])
        try:
            title = clean_title(client.summarize_title(context))
        except Exception as exc:
            print(f"[freeda] title summary failed: {type(exc).__name__}: {exc}", flush=True)
    if not title:
        title = heuristic_title(info["first_prompt"])
    set_title(info["id"], title, provider=info["provider"],
              first_prompt=info["first_prompt"][:200])
    return title


def retitle_all(client: Any = None, force: bool = True) -> list[tuple[str, str]]:
    """One-off backfill: (re)name every stored session.  Returns (name, title)."""
    out: list[tuple[str, str]] = []
    for row in list_sessions():
        path = session_path(row["name"])
        title = ensure_title(path, client=client, force=force)
        out.append((row["name"], title))
    return out


# ---------------------------------------------------------------------------
# listing / opening
# ---------------------------------------------------------------------------
def _age(seconds: float) -> str:
    seconds = max(0.0, seconds)
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    if seconds < 7 * 86400:
        return f"{int(seconds // 86400)}d"
    return time.strftime("%b %d", time.localtime(time.time() - seconds))


def _current_principal_id() -> str:
    """The principal this process is serving; owner on trusted local paths."""
    try:
        from freeda_core import access

        return str(access.effective().id)
    except Exception:  # noqa: BLE001 - a session list must still render
        return session_model.OWNER


def _reconcile_index(index: dict[str, Any],
                     name_by_id: dict[str, str]) -> bool:
    """Back-fill the Phase 3 fields and bind one chat per principal.

    Creates an index entry for any transcript that lacks one, then fills the
    Phase 3 fields on every entry. Writes only the index, never a transcript.
    Returns ``True`` when the index changed, so the caller can save it once.

    The one-chat rule is a *listing* rule (see :func:`list_sessions`): a chat
    keeps ``visibility = workspace`` here, and the canonical session is bound in
    the principal sidecar. That keeps an explicitly hidden (private) chat hidden
    instead of accidentally promoting it.
    """
    changed = False
    for session_id, name in name_by_id.items():
        record = index.get(session_id)
        if not isinstance(record, dict):
            record = {}
            index[session_id] = record
            changed = True
        if session_model.ensure_entry(session_id, record, name=name):
            changed = True
    for session_id, record in index.items():
        if not isinstance(record, dict) or session_id in name_by_id:
            continue
        if session_model.ensure_entry(session_id, record):
            changed = True

    principals = session_model.load_principals()
    active_name = session_model.shared_chat_name()
    chats: dict[str, list[tuple[float, str]]] = {}
    for session_id, record in index.items():
        if not isinstance(record, dict) or session_id not in name_by_id:
            continue
        if session_model.kind_of(record) != session_model.KIND_CHAT:
            continue
        if session_model.is_hidden(record):
            continue
        pid = session_model.principal_of(record)
        chats.setdefault(pid, []).append(
            (float(record.get("updated") or 0), session_id))

    for pid, candidates in chats.items():
        by_id = {session_id for _, session_id in candidates}
        canonical = ""
        if active_name:
            canonical = next((session_id for _, session_id in candidates
                              if name_by_id.get(session_id) == active_name), "")
        if canonical not in by_id:
            canonical = session_model.chat_session(pid, principals)
        if canonical not in by_id:
            canonical = max(candidates)[1]
        if session_model.chat_session(pid, principals) != canonical:
            session_model.bind_chat(pid, canonical, principals, save=False)
            changed = True
    if changed:
        session_model.save_principals(principals)
    return changed


def list_sessions(principal: str | None = None, *,
                  include_hidden: bool = False) -> list[dict[str, Any]]:
    """Every stored conversation the workspace should list, newest first.

    Phase 3: the index is back-filled on first load (kind, visibility,
    principal and the segment pointers) and the sidebar receives one chat row
    per principal plus any other workspace-visible rows. ``include_hidden``
    exposes the hidden rows too (tests and a future "show hidden" affordance);
    a hidden session is still on disk and still indexed for recall.
    """
    directory = session_dir()
    rows: list[dict[str, Any]] = []
    try:
        candidates = sorted(directory.iterdir())
    except OSError:
        return rows

    index = _load_index()
    described: list[tuple[Path, dict[str, Any]]] = []
    name_by_id: dict[str, str] = {}
    for path in candidates:
        if not path.is_file() or not SESSION_RE.match(path.name):
            continue
        info = describe(path)
        if not info["id"]:
            continue
        described.append((path, info))
        name_by_id[info["id"]] = path.name

    if _reconcile_index(index, name_by_id):
        _save_index(index)

    pid = str(principal or _current_principal_id())
    canonical = session_model.chat_session(pid)
    for path, info in described:
        if info["empty"]:
            continue  # nothing was ever asked; not worth a sidebar row
        stored = index.get(info["id"]) or {}
        if not include_hidden:
            if not session_model.visible_to(stored, pid):
                continue
            # One chat per principal: the rest stay on disk and indexed.
            if (session_model.kind_of(stored) == session_model.KIND_CHAT
                    and canonical and info["id"] != canonical):
                continue
        title = str(stored.get("title") or "") or heuristic_title(info["first_prompt"])
        rows.append({
            "name": info["name"],
            "id": info["id"],
            "provider": info["provider"],
            "title": title,
            "turns": info["turns"],
            "tools": info["tools"],
            "updated": info["updated"],
            "age": _age(time.time() - info["updated"]),
            "preview": info["first_prompt"][:120],
            "rotated": ".bak" in info["name"],
            "subtitle": f"{info['provider']} · {info['turns']} turns",
            "context": stored.get("context"),
            "kind": session_model.kind_of(stored),
            "visibility": session_model.visibility_of(stored),
            "principal": session_model.principal_of(stored),
        })
    rows.sort(key=lambda row: row["updated"], reverse=True)
    return rows


def _timeline_error(message: dict[str, Any]) -> bool:
    """True when PyClaw marked this tool message as failed.

    The runner stores no ``is_error`` field on the message itself, but it does
    attach a ``tool_result`` timeline entry whose summary ends in ``": error"``.
    """
    for entry in message.get("timeline") or []:
        if not isinstance(entry, dict):
            continue
        activity = entry.get("activity") or {}
        if not isinstance(activity, dict):
            continue
        if str(activity.get("summary") or "").rstrip().endswith(": error"):
            return True
    return False


def _context_for(info: dict[str, Any], items: list[dict[str, Any]],
                 stored: dict[str, Any]) -> dict[str, Any] | None:
    """Return the stored context usage, or estimate one from the transcript.

    Live turns store the provider's real usage (see ``set_context``).  A
    transcript written before that existed has none, so we estimate from the
    text it contains and mark the result ``estimated`` so the UI can say so.
    """
    context = stored.get("context")
    if isinstance(context, dict) and context:
        return context
    text = "\n".join(
        str(item.get("text") or item.get("result") or "")
        for item in items
        if isinstance(item, dict)
    )
    if not text.strip():
        return None
    try:
        from freeda_app.runtime import context_utils

        used = context_utils.estimate_tokens(text)
        context = context_utils.context_info(str(info.get("provider") or ""), "", used)
    except Exception as exc:  # noqa: BLE001 - a missing gauge is not fatal
        print(f"[freeda] could not estimate context: {type(exc).__name__}: {exc}",
              flush=True)
        return None
    context["estimated"] = True
    return context


def _without_attachments(text: str) -> str:
    """Prompt text minus the workspace's trailing <attachments> block."""
    try:
        from freeda_app.runtime import attachments

        visible, files = attachments.split(text)
    except Exception:
        return text
    if files and not visible.strip():
        names = ", ".join(f.get("name") or "file" for f in files[:3])
        return f"[attached {names}]"
    return visible


def _with_reasoning(order: list[dict[str, Any]], path: Path) -> list[dict[str, Any]]:
    """Put each turn's saved reasoning back where the model produced it."""
    from freeda_app.runtime import reasoning_store

    saved = reasoning_store.load(path.stem)
    out: list[dict[str, Any]] = []
    turn: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []

    def flush() -> None:
        tools_seen = 0
        pending = sorted(segments, key=lambda seg: int(seg.get("tools_before") or 0))
        last_text = max((i for i, it in enumerate(turn) if it["kind"] == "assistant"), default=len(turn))
        for index, it in enumerate(turn):
            while pending and (
                (it["kind"] == "tool" and int(pending[0].get("tools_before") or 0) <= tools_seen)
                or (index == last_text and it["kind"] == "assistant")
            ):
                out.append({"kind": "reasoning", "text": str(pending.pop(0).get("text") or "")})
            out.append(it)
            if it["kind"] == "tool":
                tools_seen += 1
        out.extend({"kind": "reasoning", "text": str(seg.get("text") or "")} for seg in pending)

    for item in order:
        if item["kind"] == "user":
            flush()
            turn, segments = [], saved.get(item.pop("_anchor", ""), [])
            out.append(item)
        else:
            turn.append(item)
    flush()
    return out


def _with_prompt_details(order: list[dict[str, Any]], path: Path) -> list[dict[str, Any]]:
    """Attach captured details and backfill injection text recoverable from history."""
    try:
        from freeda_app.runtime import prompt_store
        saved = prompt_store.load(path.stem)
    except Exception:
        saved = {}
    journal_details: list[tuple[str, dict[str, str]]] = []
    try:
        from freeda_app.runtime import live_turn
        for turn in live_turn.session_history(None, path.stem):
            detail = saved.get(f"turn:{turn.get('id')}")
            prompt = str(turn.get("prompt") or "")
            if detail and prompt:
                journal_details.append((prompt, detail))
    except Exception:
        pass

    def journal_detail(prompt: str):
        try:
            from freeda_core import inject
            key = inject.request(prompt).casefold().strip()
        except Exception:
            key = prompt.casefold().strip()
        for original, detail in journal_details:
            try:
                from freeda_core import inject
                other = inject.request(original).casefold().strip()
            except Exception:
                other = original.casefold().strip()
            if key and (key == other or (len(key) >= 48 and key in other)
                        or (len(other) >= 48 and other in key)):
                return detail
        return None

    for item in order:
        if item.get("kind") != "user":
            continue
        detail = saved.get(str(item.get("_anchor") or ""))
        if not detail:
            detail = journal_detail(str(item.get("text") or ""))
        if not detail:
            try:
                from freeda_app.runtime import prompt_store
                detail = prompt_store.backfill_legacy(
                    path.stem, str(item.get("_anchor") or ""), str(item.get("text") or ""))
            except Exception:
                detail = {}
        if detail:
            item["prompt_details"] = detail
    return order


def read_transcript(path: Path, max_items: int = MAX_ITEMS, *,
                    cursor: int = 0, turns_per_page: int = 8) -> dict[str, Any]:
    """Group a transcript into display items for the workspace chat area.

    Items are ``{"kind": "user"|"assistant", "text": str}`` and
    ``{"kind": "tool", "name", "args", "result", "error"}``.  Tool results are
    paired with the call that produced them so a card can show both.
    """
    entries = _entries(path)
    items: list[dict[str, Any]] = []
    pending: dict[str, dict[str, Any]] = {}
    order: list[dict[str, Any]] = []

    for entry in entries:
        if entry.get("type") != "message":
            continue
        message = entry.get("message") or {}
        role = message.get("role")
        if role == "user":
            text = _content_text(message.get("content")).strip()
            if text:
                order.append({"kind": "user", "text": text,
                              "_anchor": str(entry.get("id") or ""),
                              "_ts": _entry_timestamp(entry)})
        elif role == "assistant":
            text = _content_text(message.get("content")).strip()
            if text:
                order.append({"kind": "assistant", "text": text,
                              "_ts": _entry_timestamp(entry),
                              "_model": message.get("model") or entry.get("model") or ""})
            for call in message.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                function = call.get("function") or {}
                raw = function.get("arguments")
                args: Any = raw
                if isinstance(raw, str):
                    try:
                        args = json.loads(raw)
                    except json.JSONDecodeError:
                        args = {"arguments": raw}
                item = {
                    "kind": "tool",
                    "name": str(function.get("name") or "tool"),
                    "args": args if isinstance(args, dict) else {"arguments": args},
                    "result": "",
                    "error": False,
                }
                if call.get("id"):
                    pending[str(call["id"])] = item
                order.append(item)
        elif role == "tool":
            item = pending.get(str(message.get("tool_call_id")))
            if item is not None:
                text = _content_text(message.get("content"))
                if len(text) > MAX_RESULT_CHARS:
                    text = text[:MAX_RESULT_CHARS] + "\n\u2026 (truncated)"
                item["result"] = text
                if _timeline_error(message):
                    item["error"] = True

    order = _with_prompt_details(order, path)
    order = _with_reasoning(order, path)
    info = describe(path, entries)
    _attach_turn_metrics(order, info["id"])
    user_positions = [i for i, item in enumerate(order) if item.get("kind") == "user"]
    total_turns = len(user_positions)
    try:
        shown = max(0, min(total_turns, int(cursor)))
    except (TypeError, ValueError):
        shown = 0
    try:
        page_turns = max(1, int(turns_per_page))
    except (TypeError, ValueError):
        page_turns = 8
    end_turn = total_turns - shown
    start_turn = max(0, end_turn - page_turns)
    start_item = user_positions[start_turn] if start_turn < end_turn else 0
    end_item = user_positions[end_turn] if end_turn < total_turns else len(order)
    items = order[start_item:end_item] if total_turns else order[-max_items:]
    has_more = start_turn > 0
    stored = record(info["id"])
    return {
        "name": path.name,
        "id": info["id"],
        "provider": info["provider"],
        "title": str(stored.get("title") or "") or heuristic_title(info["first_prompt"]),
        "turns": info["turns"],
        "items": items,
        "truncated": has_more,
        "total_items": len(order),
        "cursor": total_turns - start_turn,
        "has_more": has_more,
        "loaded_messages": len(items),
        "context": _context_for(info, items, stored),
    }


def _entry_timestamp(entry: dict[str, Any]) -> float:
    try:
        return float(entry.get("ts") or entry.get("timestamp") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _attach_turn_metrics(items: list[dict[str, Any]], session_id: str) -> None:
    """Attach persisted model, throughput and completion time to each reply."""
    metric_rows: list[dict[str, Any]] = []
    if session_id:
        try:
            from freeda_app.runtime import usage_metrics

            metric_rows = [row for row in usage_metrics.turns()
                           if row.get("sid") == session_id
                           and str(row.get("src") or "") not in {"opencode", "copilot", "codex"}]
        except Exception:
            metric_rows = []
    used_rows: set[int] = set()
    user_positions = [i for i, item in enumerate(items) if item.get("kind") == "user"]
    for turn_index, start in enumerate(user_positions):
        end = user_positions[turn_index + 1] if turn_index + 1 < len(user_positions) else len(items)
        replies = [item for item in items[start + 1:end] if item.get("kind") == "assistant"]
        if not replies:
            continue
        reply = replies[-1]
        prompt_at = float(items[start].get("_ts") or 0.0)
        finished_at = float(reply.get("_ts") or 0.0)
        candidates = sorted(
            (abs(float(row.get("ts") or 0.0) - finished_at), index, row)
            for index, row in enumerate(metric_rows) if index not in used_rows
        )
        distance, metric_index, metric = candidates[0] if candidates else (0.0, -1, {})
        if metric_index >= 0 and (not finished_at or distance < 3600):
            used_rows.add(metric_index)
        model = str(reply.get("_model") or "")
        if isinstance(reply.get("_model"), dict):
            raw_model = reply["_model"]
            model = "/".join(str(raw_model.get(key) or "") for key in ("provider", "id") if raw_model.get(key))
        provider, model_id = str(metric.get("prov") or ""), str(metric.get("model") or "")
        if provider and model_id:
            model = f"{provider}/{model_id}"
        elif model_id:
            model = model_id
        tps = float(metric.get("tps") or 0.0)
        estimated = False
        if tps <= 0 and finished_at > prompt_at > 0:
            try:
                from freeda_app.runtime import context_utils

                output_tokens = int(metric.get("out") or context_utils.estimate_tokens(reply.get("text") or ""))
                tps = context_utils.tokens_per_second(output_tokens, finished_at - prompt_at)
                estimated = tps > 0
            except Exception:
                pass
        reply["turn_meta"] = {"model": model, "tps": tps,
                              "response_at": finished_at or float(metric.get("ts") or 0.0),
                              "tps_estimated": estimated}
    for item in items:
        item.pop("_ts", None)
        item.pop("_model", None)


def open_session(name: str, cursor: int = 0, turns_per_page: int = 8) -> dict[str, Any]:
    """Read a sidebar row by filename."""
    path = session_path(name)
    if not path.exists():
        raise FileNotFoundError(f"no such session: {path.name}")
    return read_transcript(path, cursor=cursor, turns_per_page=turns_per_page)


def rename(name: str, title: str) -> bool:
    """Set a title by row name (used by the workspace rename affordance)."""
    path = session_path(name)
    if not path.exists():
        return False
    info = describe(path)
    if not info["id"]:
        return False
    set_title(info["id"], clean_title(title) or heuristic_title(info["first_prompt"]),
              provider=info["provider"])
    return True


def delete_session(name: str) -> bool:
    """Permanently delete one saved transcript and its title-index entry."""
    raw_name = str(name or "")
    filename = Path(raw_name).name
    if filename != raw_name or not SESSION_RE.fullmatch(filename):
        raise ValueError("Invalid session name.")
    path = session_path(filename)
    directory = session_dir().resolve()
    if path.is_symlink() or path.resolve().parent != directory:
        raise ValueError("Session path is outside the session directory.")
    if not path.is_file():
        return False

    session_id = describe(path).get("id")
    path.unlink()
    if session_id:
        index = _load_index()
        if index.pop(str(session_id), None) is not None:
            _save_index(index)
        principals = session_model.load_principals()
        for pid, entry in list(principals.items()):
            if isinstance(entry, dict) and str(entry.get("chat") or "") == str(session_id):
                entry["chat"] = ""
                session_model.save_principals(principals)
                break
    return True
