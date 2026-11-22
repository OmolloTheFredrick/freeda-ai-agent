"""Phase 2 tool adapters: master, contacts, relationships and self memory.

These wrap :mod:`freeda_core.memory_files` — the only module that reads or
writes the four markdown files. Reads are scope-filtered against the current
principal's ``memory_scopes`` before anything reaches the model; injectable
files (relationships, Freeda's self) always queue a proposal instead of
writing.

``identity_get`` / ``identity_add`` remain as deprecated aliases for the old
owner-profile behaviour (now backed by ``master.md``) and log each use, per the
Phase 2 spec. Freeda's own self uses ``self_get`` / ``self_set`` instead: the
literal ``identity_*`` names cannot mean both the deprecated owner profile and
Freeda's self in the same release, and keeping the old behaviour is the safer
choice (see ``docs/decisions/0005-*.md``).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access, memory_files


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _scopes_for(principal: access.Principal) -> Optional[tuple[str, ...]]:
    """The principal's allowed entry scopes, or None for the owner fallback.

    With no ``access.toml`` the resolver is in owner-only compatibility mode, so
    ``None`` lets the owner see everything.
    """
    cfg = access.load_config()
    if cfg is None:
        return None
    role = cfg.roles.get(principal.role)
    return role.memory_scopes if role else ()


def _can_read_owner_files(principal: access.Principal) -> bool:
    scopes = _scopes_for(principal)
    return scopes is None or "owner" in scopes


def _contacts_text(principal: access.Principal) -> str:
    """The people directory a contacts read should see.

    Contacts are a shared directory: whoever the role policy lets use
    ``contacts_*`` may read the owner's ``contacts.md`` — including a family
    member's own record and their contacts — plus any contacts they added,
    which land in their own directory once the owner approves them. Records are
    de-duplicated by name, owner first, so a shared read never doubles an entry.
    """
    owner_id = access.OWNER_LOCAL.id
    texts = []
    if principal.id != owner_id:
        texts.append(memory_files.read_contacts_text(owner_id))
    texts.append(memory_files.read_contacts_text(principal.id))
    seen: set[str] = set()
    records: list[dict[str, Any]] = []
    for text in texts:
        for record in memory_files.parse_contacts(text):
            key = record["name"].strip().lower()
            if key in seen:
                continue
            seen.add(key)
            records.append(record)
    return "\n\n".join(memory_files.render_contact(r) for r in records)


def _render(entries: list[memory_files.Entry]) -> str:
    if not entries:
        return ""
    blocks = []
    for entry in entries:
        block = f"## {entry.title}"
        if entry.scope:
            block += f"  [{entry.scope}]"
        if entry.body:
            block += f"\n{entry.body}"
        blocks.append(block)
    return "\n\n".join(blocks)


class MasterGetTool(BaseTool):
    name = "master_get"
    description = (
        "Read the owner's private master memory: lasting facts, secrets and "
        "private preferences. Owner-only; other principals see nothing. "
        "Arguments: none."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        scopes = _scopes_for(principal)
        if scopes is not None and "owner" not in scopes:
            return ToolResult.text("master memory is not available to this principal")
        entries = memory_files.load_entries(
            memory_files.master_path(principal.id), scopes)
        text = _render(entries)
        return ToolResult.text(text or "master memory is empty")


class MasterSetTool(BaseTool):
    name = "master_set"
    description = (
        "Add a lasting fact, secret or private preference to the owner's master "
        "memory. Use when the user states something durable about themselves. "
        "Arguments: title (string), body (string), scope (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "body": {"type": "string"},
            "scope": {"type": "string", "default": "owner"},
        },
        "required": ["title", "body"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        if not _can_read_owner_files(principal):
            proposal = memory_files.write_entry(
                memory_files.master_path(principal.id),
                title=str(args.get("title", "")).strip(),
                body=str(args.get("body", "")).strip(),
                scope=str(args.get("scope") or "owner"),
                source=f"tool:master_set#{principal.id}",
                mode=memory_files.DIRECT, tainted=_tainted(), actor=principal.id)
            return ToolResult.text(_describe(proposal, "queued for approval"))
        result = memory_files.write_entry(
            memory_files.master_path(principal.id),
            title=str(args.get("title", "")).strip(),
            body=str(args.get("body", "")).strip(),
            scope=str(args.get("scope") or "owner"),
            source=f"tool:master_set#{principal.id}",
            mode=memory_files.DIRECT, tainted=_tainted(), actor=principal.id)
        return ToolResult.text(_describe(result, "saved to master memory"))


class ContactsSearchTool(BaseTool):
    name = "contacts_search"
    description = (
        "Search contacts by name, email, role or notes. Call before emailing "
        "someone or when the user mentions a person. Arguments: query (string)."
    )
    parameters = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        query = str(args.get("query", "")).strip().lower()
        if not query:
            return ToolResult.text("query is required", is_error=True)
        records = memory_files.parse_contacts(_contacts_text(principal))
        hits = [
            r for r in records
            if query in (r["name"] + " "
                         + " ".join(memory_files._as_text(v) for v in r["fields"].values())
                         ).lower()
        ]
        if not hits:
            return ToolResult.text(f"no contact matches {query!r}")
        return ToolResult.text("\n".join(
            f"- {r['name']} <{memory_files._contact_email(r['fields']) or 'no email'}>"
            for r in hits))


class ContactsGetTool(BaseTool):
    name = "contacts_get"
    description = "Return one full contact record by name, with fuzzy matching. Arguments: name (string)."
    parameters = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        name = str(args.get("name", "")).strip()
        if not name:
            return ToolResult.text("name is required", is_error=True)
        records = memory_files.parse_contacts(_contacts_text(principal))
        matches = memory_files.match_contacts(records, name)
        if not matches:
            return ToolResult.text(f"contact {name!r} not found", is_error=True)
        if len(matches) > 1:
            options = "\n".join(f"- {r['name']}" for r in matches)
            return ToolResult.text(
                f"Multiple contacts match {name!r}:\n{options}\n"
                "Call contacts_get with the full name.")
        record = matches[0]
        return ToolResult.text(
            f"## {record['name']}\n{memory_files.format_fields(record['fields'])}")


class ContactsSetTool(BaseTool):
    name = "contacts_set"
    description = (
        "Add or replace one contact record. Arguments: name (string), "
        "fields (object of key->value, e.g. {'primary email': '…'})."
    )
    parameters = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "fields": {"type": "object"},
        },
        "required": ["name"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        name = str(args.get("name", "")).strip()
        fields = args.get("fields") or {}
        if not name:
            return ToolResult.text("name is required", is_error=True)
        if not isinstance(fields, dict):
            return ToolResult.text("fields must be an object", is_error=True)
        target = memory_files.contacts_path(principal.id)
        if _tainted() or not _can_read_owner_files(principal):
            memory_files.propose(target, title=name, body="", kind="contact",
                                 source=f"tool:contacts_set#{principal.id}",
                                 actor=principal.id, body_fields=fields)
            return ToolResult.text(f"queued contact {name!r} for approval")
        memory_files.append_contact(target, name, fields)
        return ToolResult.text(f"saved contact {name!r}")


class RelationshipGetTool(BaseTool):
    name = "relationship_get"
    description = (
        "Read the relationship edges on file (person -> owner/Freeda, kind, "
        "tone). Arguments: person (optional string)."
    )
    parameters = {
        "type": "object",
        "properties": {"person": {"type": "string"}},
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        scopes = _scopes_for(principal)
        entries = memory_files.load_entries(
            memory_files.relationships_path(principal.id), scopes)
        person = str(args.get("person", "")).strip().lower()
        if person:
            entries = [e for e in entries if person in e.title.lower()]
        text = _render(entries)
        return ToolResult.text(text or "no relationships on file")


class RelationshipSetTool(BaseTool):
    name = "relationship_set"
    description = (
        "Propose a relationship edge: person -> owner or Freeda, its kind and "
        "tone. Queued for owner approval, never written directly. Arguments: "
        "person (string), body (string), scope (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "person": {"type": "string"},
            "body": {"type": "string"},
            "scope": {"type": "string", "default": "owner"},
        },
        "required": ["person", "body"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        target = memory_files.relationships_path(principal.id)
        proposal = memory_files.propose(
            target, title=str(args.get("person", "")).strip(),
            body=str(args.get("body", "")).strip(),
            scope=str(args.get("scope") or "owner"),
            source=f"tool:relationship_set#{principal.id}", actor=principal.id)
        return ToolResult.text(
            f"proposed relationship {proposal['title']!r} ({proposal['id']}) — "
            "awaiting owner approval")


class SelfGetTool(BaseTool):
    name = "self_get"
    description = (
        "Read Freeda's own memory: her facts, personality, principles and "
        "tendencies. Arguments: none."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        entries = memory_files.parse_entries(
            memory_files._read(memory_files.global_identity_path()))
        text = _render(entries)
        return ToolResult.text(text or "Freeda's self memory is empty")


class SelfSetTool(BaseTool):
    name = "self_set"
    description = (
        "Propose an edit to Freeda's own memory (a principle, a trait, a "
        "tendency). Queued for owner approval; never written directly. "
        "Arguments: title (string), body (string), scope (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "body": {"type": "string"},
            "scope": {"type": "string", "default": "owner"},
        },
        "required": ["title", "body"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        target = memory_files.global_identity_path()
        proposal = memory_files.propose(
            target, title=str(args.get("title", "")).strip(),
            body=str(args.get("body", "")).strip(),
            scope=str(args.get("scope") or "owner"),
            source=f"tool:self_set#{principal.id}", actor=principal.id)
        return ToolResult.text(
            f"proposed self edit {proposal['title']!r} ({proposal['id']}) — "
            "awaiting owner approval")


# --------------------------------------------------------------------------- aliases

class IdentityGetTool(BaseTool):
    """Deprecated: the old owner-profile read, now backed by master.md."""
    name = "identity_get"
    description = (
        "Deprecated alias for master_get: read the owner's identity notes. "
        "Arguments: none."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        memory_files.log_alias("identity_get", _principal().id)
        return await MasterGetTool().execute(call_id, args)


class IdentityAddTool(BaseTool):
    """Deprecated: the old owner-profile append, now backed by master.md."""
    name = "identity_add"
    description = (
        "Deprecated alias for master_set: append a lasting fact or preference "
        "to the owner's identity notes. Arguments: line (string), section "
        "(optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "line": {"type": "string"},
            "section": {"type": "string", "default": "Preferences"},
        },
        "required": ["line"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal()
        memory_files.log_alias("identity_add", principal.id)
        line = str(args.get("line", "")).strip()
        section = str(args.get("section") or "Preferences").strip().lstrip("#").strip()
        return await MasterSetTool().execute(
            call_id, {"title": section or "Preferences", "body": line})


# --------------------------------------------------------------------------- helpers

_TAINT = {"value": False}


def set_tainted(value: bool) -> None:
    """Phase 4 wires the real taint flag here; default is not tainted."""
    _TAINT["value"] = bool(value)


def _tainted() -> bool:
    return bool(_TAINT["value"])


def _describe(result: dict, committed_word: str) -> str:
    if result.get("committed") is not None:
        entry = result["committed"]
        return f"{committed_word}: {entry.title}"
    proposal = result.get("proposal") or {}
    return (f"queued for approval ({proposal.get('id', '?')}): "
            f"{proposal.get('title', '')}")
