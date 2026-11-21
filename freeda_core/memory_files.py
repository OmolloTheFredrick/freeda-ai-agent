"""The single parser/writer for Freeda's markdown memory files (Phase 2).

Phase 2 splits the one polluted ``freeda_identity.md`` into four purpose-built
files and makes this module the *only* thing that reads or writes them:

  * ``principals/<pid>/master.md``        private owner notes
  * ``principals/<pid>/contacts.md``      the people directory (record format)
  * ``principals/<pid>/relationships.md`` edges: person -> owner/Freeda
  * ``global/identity.md``                Freeda's own self

Two on-disk dialects share the file family:

  * **entries** — ``## Title`` then an optional ``<!-- id: … scope: … -->``
    block then a body. Used by master, relationships and identity. This is the
    spec's §9.2 entry format.
  * **records** — ``## Name`` plus ``- key: value`` bullets. Used by contacts,
    and kept byte-for-byte compatible with the legacy parser so the email
    modules produce identical output before and after migration.

Every entry carries a ``scope`` (``owner`` | ``all`` | ``role:<name>``); a
loader returns only the entries the caller's ``memory_scopes`` allow, before
anything reaches the model.

Writes are gated (spec §9.3): injectable files (identity, relationships) always
go to a ``<file>.pending.jsonl`` proposal queue and are committed only on owner
approval; a tainted turn can propose but never commit anything.

Standard library only.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Optional

from . import paths

# --------------------------------------------------------------------------- paths

def legacy_home() -> Path:
    """The pre-Phase-2 location (``~/.pyclaw``), overridable for tests."""
    raw = os.environ.get("FREEDA_LEGACY_HOME")
    return Path(raw).expanduser() if raw else Path.home() / ".pyclaw"


def legacy_identity_path() -> Path:
    return legacy_home() / "freeda_identity.md"


def legacy_contacts_path() -> Path:
    return legacy_home() / "freeda_contacts.md"


def master_path(pid: str = "owner") -> Path:
    return paths.principal_root(pid) / "master.md"


def contacts_path(pid: str = "owner") -> Path:
    return paths.principal_root(pid) / "contacts.md"


def relationships_path(pid: str = "owner") -> Path:
    return paths.principal_root(pid) / "relationships.md"


def global_identity_path() -> Path:
    return paths.home() / "global" / "identity.md"


def pending_path(target: Path) -> Path:
    """The proposal queue that sits beside an injectable file."""
    target = Path(target)
    return target.with_name(target.name + ".pending.jsonl")


def audit_path() -> Path:
    return paths.home() / "state" / "audit.jsonl"


# --------------------------------------------------------------------------- entries

_SCOPE_DEFAULT = "owner"
_META_RE = re.compile(r"^<!--(.*?)-->\s*$")
_TITLE_RE = re.compile(r"^##\s+(.*\S)\s*$")


@dataclass
class Entry:
    title: str
    body: str = ""
    id: str = ""
    scope: str = _SCOPE_DEFAULT
    updated: str = ""
    source: str = ""

    def effective_scope(self) -> str:
        return (self.scope or _SCOPE_DEFAULT).strip() or _SCOPE_DEFAULT


def new_id() -> str:
    return "e_" + secrets.token_hex(3)


def stable_id(seed: str) -> str:
    """A deterministic entry id, so re-running a migration is idempotent."""
    return "e_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:6]


def _now_date() -> str:
    return time.strftime("%Y-%m-%d")


def parse_meta(inner: str) -> dict[str, str]:
    """Parse ``id: e_1  scope: owner  source: turn:…`` into a dict.

    Key/value pairs are separated by two or more spaces, which matches the
    render format and keeps ``source`` values (turn pointers) intact.
    """
    meta: dict[str, str] = {}
    for chunk in re.split(r"\s{2,}", inner.strip()):
        if not chunk or ":" not in chunk:
            continue
        key, value = chunk.split(":", 1)
        meta[key.strip().lower()] = value.strip()
    return meta


def parse_entries(text: str) -> list[Entry]:
    """Parse a prose-memory file into :class:`Entry` objects."""
    entries: list[Entry] = []
    current: Optional[Entry] = None
    body: list[str] = []

    def flush() -> None:
        nonlocal current, body
        if current is not None:
            current.body = "\n".join(body).strip("\n")
            entries.append(current)
        current, body = None, []

    for raw in (text or "").splitlines():
        line = raw.rstrip()
        title = _TITLE_RE.match(line)
        if title:
            flush()
            current = Entry(title=title.group(1))
            continue
        if current is None:
            continue
        meta_match = _META_RE.match(line.strip())
        if meta_match and not current.id and not body:
            meta = parse_meta(meta_match.group(1))
            current.id = meta.get("id", "")
            current.scope = meta.get("scope", current.scope)
            current.updated = meta.get("updated", "")
            current.source = meta.get("source", "")
            continue
        body.append(line)
    flush()
    return entries


def render_entries(entries: Iterable[Entry]) -> str:
    blocks: list[str] = []
    for entry in entries:
        header = f"## {entry.title}".rstrip()
        meta_bits = [f"id: {entry.id or new_id()}",
                     f"scope: {entry.effective_scope()}"]
        if entry.updated:
            meta_bits.append(f"updated: {entry.updated}")
        if entry.source:
            meta_bits.append(f"source: {entry.source}")
        block = f"{header}\n<!-- " + "  ".join(meta_bits) + " -->"
        if entry.body:
            block += f"\n{entry.body}"
        blocks.append(block)
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def visible(entry: Entry, scopes: Optional[Iterable[str]]) -> bool:
    """Is ``entry`` visible to a principal with these ``memory_scopes``?"""
    if scopes is None:
        return True
    return entry.effective_scope() in set(scopes)


def load_entries(path: Path, scopes: Optional[Iterable[str]] = None) -> list[Entry]:
    return [e for e in parse_entries(_read(path)) if visible(e, scopes)]


def _read(path: Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def append_entry(path: Path, title: str, body: str = "", *,
                 scope: str = _SCOPE_DEFAULT, source: str = "",
                 updated: str = "") -> Entry:
    """Append one entry to a file, atomically, creating the file if needed."""
    path = Path(path)
    entry = Entry(title=title, body=body, id=new_id(),
                  scope=scope, source=source, updated=updated or _now_date())
    existing = parse_entries(_read(path))
    existing.append(entry)
    paths.write_private(path, render_entries(existing))
    return entry


# --------------------------------------------------------------------------- contacts

_NESTED_BULLET = re.compile(r"^\s+-\s+(.+)$")


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _as_text(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    return str(value or "").strip()


def _contact_email(fields: dict[str, Any]) -> str:
    for key in ("primary email", "email", "work email", "other emails"):
        value = fields.get(key)
        if isinstance(value, list):
            for item in value:
                if str(item).strip():
                    return str(item).strip()
        elif str(value or "").strip():
            return str(value).strip()
    return ""


def _add_nested(fields: dict[str, Any], key: str, value: str) -> None:
    current = fields.get(key)
    if isinstance(current, list):
        current.append(value)
    elif current:
        fields[key] = [current, value]
    else:
        fields[key] = [value]


def _add_continuation(fields: dict[str, Any], key: str, value: str) -> None:
    current = fields.get(key)
    if isinstance(current, list):
        if current:
            current[-1] = f"{current[-1]} {value}".strip()
        else:
            current.append(value)
    elif current:
        fields[key] = f"{current} {value}".strip()
    else:
        fields[key] = value


def _parse_field(line: str) -> Optional[tuple[str, str]]:
    stripped = line.strip()
    if not stripped.startswith("- "):
        return None
    content = stripped[2:].strip()
    if not content:
        return None
    if content.startswith("**"):
        end = content.find("**", 2)
        if end == -1:
            return None
        key = content[2:end].strip().rstrip(":")
        rest = content[end + 2:].strip()
        if not rest.startswith(":"):
            return None
        return key, rest[1:].strip()
    if ":" not in content:
        return None
    key, value = content.split(":", 1)
    key = key.strip()
    if not key or key.lower().startswith(("http", "https")):
        return None
    return key, value.strip()


def parse_contacts(text: str) -> list[dict[str, Any]]:
    """Parse ``## Name`` + ``- key: value`` records (legacy-compatible)."""
    out: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None
    last_key: Optional[str] = None

    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if line.startswith("## "):
            if current:
                out.append(current)
            current = {"name": line[3:].strip(), "fields": {}}
            last_key = None
            continue
        if current is None:
            continue
        if not line.strip():
            last_key = None
            continue
        parsed = _parse_field(line)
        if parsed:
            key, value = parsed
            key = key.lower()
            if key in current["fields"] and value:
                _add_nested(current["fields"], key, value)
            else:
                current["fields"][key] = value
            last_key = key
            continue
        if line[:1].isspace():
            nested = _NESTED_BULLET.match(line)
            if nested and last_key:
                _add_nested(current["fields"], last_key, nested.group(1).strip())
                continue
            if last_key:
                _add_continuation(current["fields"], last_key, line.strip())
                continue
        last_key = None

    if current:
        out.append(current)
    return out


def format_fields(fields: dict[str, Any]) -> str:
    lines: list[str] = []
    for key, value in fields.items():
        if isinstance(value, list):
            lines.append(f"- {key}:")
            lines.extend(f"  - {item}" for item in value)
        else:
            lines.append(f"- {key}: {value}")
    return "\n".join(lines)


def render_contact(record: dict[str, Any]) -> str:
    return f"## {record['name']}\n{format_fields(record.get('fields') or {})}"


def match_contacts(records: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    query = str(name or "").strip().lower()
    if not query:
        return []
    exact = [r for r in records if r["name"].strip().lower() == query]
    if exact:
        return exact
    contains = [r for r in records if query in r["name"].lower()]
    if contains:
        return contains
    reverse = [r for r in records if r["name"].lower() in query]
    if reverse:
        return reverse
    by_lower = {r["name"].lower(): r for r in records}
    close = difflib.get_close_matches(query, list(by_lower), n=5, cutoff=0.5)
    return [by_lower[item] for item in close]


def append_contact(path: Path, name: str, fields: dict[str, Any]) -> None:
    """Append a contact record, replacing an existing same-named record."""
    path = Path(path)
    text = _read(path)
    records = parse_contacts(text)
    fields = {str(k).strip().lower(): v for k, v in (fields or {}).items()}
    replaced = False
    for record in records:
        if record["name"].strip().lower() == str(name).strip().lower():
            record["name"] = name
            record["fields"] = fields
            replaced = True
            break
    if not replaced:
        records.append({"name": name, "fields": fields})
    body = "\n\n".join(render_contact(r) for r in records)
    paths.write_private(path, body.rstrip() + "\n")


# --------------------------------------------------------------------------- reading (with legacy fallback)

def read_master_text(pid: str = "owner") -> str:
    """Master memory for a principal, falling back to the legacy identity file."""
    text = _read(master_path(pid))
    if text.strip():
        return text
    return _read(legacy_identity_path())


def read_contacts_text(pid: str = "owner") -> str:
    """Contacts memory, falling back to the legacy contacts file."""
    text = _read(contacts_path(pid))
    if text.strip():
        return text
    return _read(legacy_contacts_path())


# --------------------------------------------------------------------------- write policy + proposals

DIRECT = "direct"      # owner, not tainted: write straight through
PROPOSE = "propose"    # always queue for approval (identity, relationships)

_ENTRY_FILES = "entry"


def _append_audit(record: dict[str, Any]) -> None:
    try:
        line = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
        path = audit_path()
        paths.ensure_private_dir(path.parent)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)
    except OSError:
        pass


def log_alias(name: str, principal: str = "owner") -> None:
    _append_audit({"ts": int(time.time()), "event": "alias", "tool": name,
                   "principal": principal})


def propose(target: Path, *, title: str, body: str = "",
            scope: str = _SCOPE_DEFAULT, source: str = "",
            actor: str = "owner", kind: str = _ENTRY_FILES,
            body_fields: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Queue a write for approval; returns the stored proposal."""
    proposal = {
        "id": "p_" + secrets.token_hex(4),
        "ts": int(time.time()),
        "kind": kind,
        "target": str(target),
        "title": title,
        "body": body,
        "scope": scope or _SCOPE_DEFAULT,
        "source": source,
        "actor": actor,
    }
    if body_fields is not None:
        proposal["body_fields"] = body_fields
    queue = pending_path(Path(target))
    existing = list_pending(Path(target))
    existing.append(proposal)
    text = "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in existing)
    paths.write_private(queue, text)
    return proposal


def list_pending(target: Path) -> list[dict[str, Any]]:
    queue = pending_path(Path(target))
    out: list[dict[str, Any]] = []
    for line in _read(queue).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("id"):
            out.append(item)
    return out


def resolve_pending(target: Path, proposal_id: str, *,
                    accept: bool = True) -> Optional[dict[str, Any]]:
    """Accept (commit) or reject a queued proposal; returns it, or None."""
    target = Path(target)
    items = list_pending(target)
    chosen = next((p for p in items if p.get("id") == proposal_id), None)
    if chosen is None:
        return None
    remaining = [p for p in items if p.get("id") != proposal_id]
    queue = pending_path(target)
    if remaining:
        text = "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in remaining)
        paths.write_private(queue, text)
    else:
        try:
            queue.unlink()
        except OSError:
            pass
    if accept:
        if chosen.get("kind") == "contact":
            append_contact(target, chosen["title"], chosen.get("body_fields") or {})
        else:
            append_entry(target, chosen["title"], chosen.get("body", ""),
                         scope=chosen.get("scope", _SCOPE_DEFAULT),
                         source=chosen.get("source", ""))
    _append_audit({"ts": int(time.time()), "event":
                   "proposal_accepted" if accept else "proposal_rejected",
                   "id": proposal_id, "target": str(target)})
    return chosen


def write_entry(target: Path, *, title: str, body: str = "",
                scope: str = _SCOPE_DEFAULT, source: str = "",
                mode: str = DIRECT, tainted: bool = False,
                actor: str = "owner") -> dict[str, Any]:
    """Apply the write policy for one entry.

    Returns ``{"committed": Entry|None, "proposal": dict|None}``. ``DIRECT``
    commits when the turn is not tainted; everything else queues a proposal.
    """
    if mode == DIRECT and not tainted:
        entry = append_entry(Path(target), title, body, scope=scope, source=source)
        return {"committed": entry, "proposal": None}
    proposal = propose(Path(target), title=title, body=body, scope=scope,
                       source=source, actor=actor)
    return {"committed": None, "proposal": proposal}


# --------------------------------------------------------------------------- migration helpers

def _render_entries_for(sections: dict[str, str]) -> str:
    entries = [Entry(title=title, body=body, id=stable_id(title),
                     scope=_SCOPE_DEFAULT)
               for title, body in sections.items()]
    return render_entries(entries)
