"""Session model and visibility (Phase 3 of the implementation plan).

Freeda keeps two indexes of conversations:

  * ``~/.freeda/sessions.json``      chat sessions (the master), keyed by an
    opaque session id
  * ``~/.freeda/code_sessions.json`` project sessions, keyed ``c-<ts>-<hex>``

Phase 3 gives every entry the fields the spec defines and makes the workspace
show *one* chat per principal and *one* project session per folder. The fields
live in the index only: a transcript is never rewritten, and a hidden session is
still on disk and still indexed (Phase 4's archive recalls it).

Fields (spec §10.1)::

    kind            chat | project | internal
    visibility      workspace | hidden
    principal       the owner of the session
    parent          the spawning session, or null
    project         the code folder for project sessions, or null
    segments        physical transcript file names, oldest first
    active_segment  the file turns append to
    summary         latest summary pointer (Phase 5 fills it)
    compactions     compaction records (Phase 5 fills it)

"One chat per principal" is a principal -> session-id mapping held in the
sidecar ``~/.freeda/session_principals.json`` (``{"owner": {"chat": "<id>"}}``),
never a rename of the opaque keys.

Standard library only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from . import paths

# --------------------------------------------------------------------------- vocabulary

KIND_CHAT = "chat"
KIND_PROJECT = "project"
KIND_INTERNAL = "internal"
KINDS = (KIND_CHAT, KIND_PROJECT, KIND_INTERNAL)

VISIBILITY_WORKSPACE = "workspace"
VISIBILITY_HIDDEN = "hidden"
VISIBILITIES = (VISIBILITY_WORKSPACE, VISIBILITY_HIDDEN)

OWNER = "owner"

#: File-name fragments that mark a physical transcript as an internal run:
#: sub-agent runs, cron/automation, terminal one-offs, widget one-shots
#: (news summaries, titles) and compaction workers (spec §10.2).
INTERNAL_MARKERS = (
    "subagent", "sub-agent", "sub_agent", "cron", "widget", "news",
    "title", "compaction", "terminal", "oneshot", "one-shot",
)

#: The Phase 3 fields every session entry carries. Phase 5 adds ``pinned``
#: (decisions/constraints copied through compaction verbatim) and ``handover``
#: (the pending block prepended to the first turn of a new segment).
MODEL_FIELDS = (
    "kind", "visibility", "principal", "parent", "project",
    "segments", "active_segment", "summary", "compactions",
    "pinned", "handover",
)


# --------------------------------------------------------------------------- classification

def classify_name(name: str) -> tuple[str, str]:
    """Best-effort ``(kind, visibility)`` from a transcript's file name."""
    low = str(name or "").lower()
    if any(marker in low for marker in INTERNAL_MARKERS):
        return KIND_INTERNAL, VISIBILITY_HIDDEN
    return KIND_CHAT, VISIBILITY_WORKSPACE


def kind_of(record: Mapping[str, Any] | None) -> str:
    kind = str((record or {}).get("kind") or "").strip()
    return kind if kind in KINDS else KIND_CHAT


def visibility_of(record: Mapping[str, Any] | None) -> str:
    visibility = str((record or {}).get("visibility") or "").strip()
    if visibility in VISIBILITIES:
        return visibility
    return VISIBILITY_HIDDEN if kind_of(record) == KIND_INTERNAL else VISIBILITY_WORKSPACE


def principal_of(record: Mapping[str, Any] | None) -> str:
    return str((record or {}).get("principal") or "").strip() or OWNER


def is_hidden(record: Mapping[str, Any] | None) -> bool:
    """Hidden by kind or by an explicit ``visibility = hidden``."""
    return (kind_of(record) == KIND_INTERNAL
            or visibility_of(record) == VISIBILITY_HIDDEN)


def visible_to(record: Mapping[str, Any] | None, principal: str = OWNER) -> bool:
    """A workspace row is visible when it is not hidden and the principal owns it."""
    if is_hidden(record):
        return False
    return principal_of(record) == (str(principal or "").strip() or OWNER)


def segment_name(session_id: str) -> str:
    """The canonical log file name for a conversation id (code mode)."""
    safe = "".join(c if (c.isalnum() or c in "._-") else "_"
                   for c in str(session_id or ""))
    return f"{safe}.jsonl"


# --------------------------------------------------------------------------- defaults / back-fill

def defaults(*, kind: str = KIND_CHAT, visibility: Optional[str] = None,
             principal: str = OWNER, parent: Optional[str] = None,
             project: Optional[str] = None,
             segments: Optional[Iterable[str]] = None) -> dict[str, Any]:
    """The Phase 3 fields with defaults; ``visibility`` follows ``kind``."""
    segs = [str(s) for s in (segments or []) if str(s)]
    if visibility is None:
        visibility = (VISIBILITY_HIDDEN if kind == KIND_INTERNAL
                      else VISIBILITY_WORKSPACE)
    return {
        "kind": kind,
        "visibility": visibility,
        "principal": str(principal or OWNER),
        "parent": parent,
        "project": project,
        "segments": segs,
        "active_segment": segs[-1] if segs else "",
        "summary": "",
        "compactions": [],
        "pinned": {"decisions": [], "constraints": []},
        "handover": {},
    }


def ensure_entry(session_id: str, record: dict[str, Any], *, name: str = "",
                 kind: Optional[str] = None, project: Optional[str] = None,
                 parent: Optional[str] = None, principal: str = OWNER) -> bool:
    """Back-fill the Phase 3 fields on one index entry, in place.

    Returns ``True`` when the entry changed, so a caller saves the index once.
    Existing values are never overwritten and the transcript is never touched.
    """
    if not isinstance(record, dict):
        return False
    changed = False

    if name and not record.get("segments"):
        record["segments"] = [name]
        changed = True
    if "active_segment" not in record:
        record["active_segment"] = (record.get("segments") or [""])[-1]
        changed = True

    if not record.get("kind"):
        if kind is None:
            kind = (KIND_PROJECT if project
                    else classify_name(name or session_id)[0])
        record["kind"] = kind
        changed = True
    effective_kind = kind_of(record)

    if not record.get("visibility"):
        record["visibility"] = (VISIBILITY_HIDDEN
                                if effective_kind == KIND_INTERNAL
                                else VISIBILITY_WORKSPACE)
        changed = True
    if not record.get("principal"):
        record["principal"] = str(principal or OWNER)
        changed = True
    if "parent" not in record:
        record["parent"] = parent
        changed = True
    if "project" not in record or (project and not record.get("project")):
        record["project"] = project if project else record.get("project")
        changed = True
    if "summary" not in record:
        record["summary"] = ""
        changed = True
    if "compactions" not in record:
        record["compactions"] = []
        changed = True
    pinned = record.get("pinned")
    if not isinstance(pinned, dict):
        record["pinned"] = {"decisions": [], "constraints": []}
        changed = True
    else:
        if "decisions" not in pinned:
            pinned["decisions"] = []
            changed = True
        if "constraints" not in pinned:
            pinned["constraints"] = []
            changed = True
    if not isinstance(record.get("handover"), dict):
        record["handover"] = {}
        changed = True
    return changed


# --------------------------------------------------------------------------- principal sidecar

def principals_path() -> Path:
    raw = os.environ.get("FREEDA_SESSION_PRINCIPALS")
    return Path(raw).expanduser() if raw else paths.home() / "session_principals.json"


def load_principals() -> dict[str, Any]:
    try:
        data = json.loads(principals_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_principals(data: Mapping[str, Any]) -> None:
    try:
        paths.write_private(principals_path(),
                            json.dumps(dict(data), indent=2, ensure_ascii=False) + "\n")
    except OSError:
        pass


def chat_session(principal: str = OWNER,
                 principals: Optional[Mapping[str, Any]] = None) -> str:
    """The canonical chat session bound to ``principal``, or ``""``."""
    data = principals if principals is not None else load_principals()
    entry = data.get(str(principal or OWNER)) or {}
    if not isinstance(entry, dict):
        return ""
    return str(entry.get("chat") or "")


def shared_chat_path() -> Path:
    """The desktop/mobile shared transcript record (``shared_chat.json``)."""
    raw = os.environ.get("FREEDA_SHARED_CHAT")
    return Path(raw).expanduser() if raw else paths.home() / "shared_chat.json"


def shared_chat_name() -> str:
    """The file name of the chat currently in use, or ``""``.

    The desktop publishes this so the mobile bridge can follow the same
    transcript; Phase 3 also uses it to keep the one visible Chat row on the
    session the user is actually in.
    """
    try:
        data = json.loads(shared_chat_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return Path(str((data or {}).get("path") or "")).name


def bind_chat(principal: str, session_id: str,
              principals: Optional[dict[str, Any]] = None,
              *, save: bool = True) -> None:
    """Bind ``principal`` to its one logical chat session."""
    data = principals if principals is not None else load_principals()
    if not isinstance(data, dict):
        data = {}
    entry = data.setdefault(str(principal or OWNER), {})
    if not isinstance(entry, dict):
        entry = {}
        data[str(principal or OWNER)] = entry
    entry["chat"] = str(session_id or "")
    if save:
        save_principals(data)
