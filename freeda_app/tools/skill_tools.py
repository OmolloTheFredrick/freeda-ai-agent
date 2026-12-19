"""Procedural memory: a reviewed catalog of reusable procedures.

Freeda keeps two plain-Markdown catalogs:

  * ``~/.pyclaw/freeda_skills.md``       global procedures
  * ``<project>/.freeda/skills.md``      procedures specific to one project

Only ``active`` skills are injected into the system prompt, and only their
id + "use when" line. The full recipe stays on disk until ``skill_read`` asks
for it, so the always-loaded index costs a few tokens per skill instead of the
whole catalog.

New skills are written as ``draft``. Freeda can record what she learned, but a
draft is never offered as a reusable recipe until it is approved::

    .venv/bin/python skill_tools.py list
    .venv/bin/python skill_tools.py promote <id> --evidence "why it is trusted"

Every execution is logged to ``~/.pyclaw/freeda_skill_history.jsonl`` with the
outcome and the evidence that verified it, so a recipe that keeps failing can
be spotted and corrected instead of being trusted forever.

This complements the other two memories rather than replacing them:

  * ``master_set``    - who the user is: standing preferences, lasting facts
  * ``memory_add``    - episodic recall: facts and decisions, searched on demand
  * ``skill_*``       - procedural: how to do a repeatable task
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.runtime import approvals

HOME = Path.home() / ".pyclaw"
GLOBAL_SKILLS = HOME / "freeda_skills.md"
HISTORY = HOME / "freeda_skill_history.jsonl"
LOCK_FILE = HOME / ".skills.lock"

SKILL_MARKER = "## Skill: "
SKILL_RE = re.compile(r"^## Skill:\s+([a-z0-9][a-z0-9-]*)\s*$")
FIELD_RE = re.compile(r"^- \*\*([^*]+):\*\*\s*(.*)$")

MAX_ID = 64
MAX_USE_WHEN = 300
MAX_STEPS = 4000
MAX_EVIDENCE = 300

STATUS_ACTIVE = "active"
STATUS_DRAFT = "draft"
OUTCOMES = ("success", "failed", "partial")

SKELETON = (
    "# Freeda Skills\n"
    "\n"
    "<!-- Drafts are recorded by skill_add and need review:\n"
    "     python skill_tools.py promote <id> --evidence \"...\" -->\n"
)

_THREAD_LOCK = threading.RLock()


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
def project_root() -> Path:
    """Directory that owns project-scoped skills."""
    override = os.environ.get("FREEDA_PROJECT_DIR")
    if override:
        return Path(override).expanduser().resolve()
    from freeda_app.paths import repo_root
    return repo_root()


def project_skills() -> Path:
    return project_root() / ".freeda" / "skills.md"


def catalogs() -> List[Tuple[str, Path]]:
    return [("global", GLOBAL_SKILLS), ("project", project_skills())]


# ---------------------------------------------------------------------------
# Locking and atomic writes
# ---------------------------------------------------------------------------
@contextmanager
def _file_lock() -> Iterator[None]:
    """Cross-process lock: the catalog is shared by the orb, TUI and CLI."""
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK:
        with LOCK_FILE.open("a+") as handle:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _atomic_write(path: Path, text: str) -> None:
    """Write via a temp file + rename so readers never see half a catalog."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_text(path: Path) -> str:
    try:
        return path.read_text()
    except (OSError, UnicodeDecodeError):
        return ""


# ---------------------------------------------------------------------------
# Parsing and rendering
# ---------------------------------------------------------------------------
def _parse(text: str) -> List[Dict[str, Any]]:
    """Parse the markdown catalog into ``{id, fields, steps}`` records.

    Only lines matching ``## Skill: <id>`` open a block, so a heading inside a
    recipe's steps cannot forge a new skill.
    """
    skills: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    in_steps = False

    for raw in text.splitlines():
        match = SKILL_RE.match(raw)
        if match:
            current = {"id": match.group(1), "fields": {}, "steps": []}
            skills.append(current)
            in_steps = False
            continue
        if current is None:
            continue

        stripped = raw.strip()
        if not in_steps:
            field = FIELD_RE.match(stripped)
            if field:
                current["fields"][field.group(1).strip().lower()] = field.group(2).strip()
                continue
            if stripped.lower() in {"**steps:**", "**steps**:"}:
                in_steps = True
            continue

        current["steps"].append(raw.rstrip())

    for skill in skills:
        lines = skill["steps"]
        while lines and not lines[-1].strip():
            lines.pop()
        skill["steps"] = "\n".join(lines).strip()
    return skills


def _render(skill: Dict[str, Any]) -> str:
    fields = skill["fields"]
    lines = [
        f"{SKILL_MARKER}{skill['id']}",
        f"- **Use when:** {fields.get('use when', '')}",
        f"- **Status:** {fields.get('status', STATUS_DRAFT) or STATUS_DRAFT}",
        f"- **Scope:** {fields.get('scope', 'global')}",
        f"- **Learned:** {fields.get('learned', '')}",
    ]
    for key in ("verified", "last used"):
        if fields.get(key):
            lines.append(f"- **{key.title()}:** {fields[key]}")
    lines += ["", "**Steps:**", skill["steps"]]
    return "\n".join(lines).rstrip()


def _preamble(text: str) -> str:
    head: List[str] = []
    for line in text.splitlines():
        if SKILL_RE.match(line):
            break
        head.append(line)
    return "\n".join(head).strip() or SKELETON.strip()


def _compose(preamble: str, skills: List[Dict[str, Any]]) -> str:
    if not skills:
        return preamble.rstrip() + "\n"
    blocks = "\n\n".join(_render(skill) for skill in skills)
    return preamble.rstrip() + "\n\n" + blocks + "\n"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def _clean_id(value: Any) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return slug[:MAX_ID].strip("-")


def _clean_use_when(value: Any) -> str:
    # Collapsed to one line on purpose: a multi-line value could otherwise
    # inject a ``## Skill:`` heading into the catalog.
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:MAX_USE_WHEN].rstrip()


def _clean_steps(value: Any) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    lines: List[str] = []
    for line in text.splitlines():
        if SKILL_RE.match(line):            # cannot forge a new block
            continue
        if line.strip().lower() in {"**steps:**", "**steps**:"}:
            continue
        lines.append(line.rstrip())
    text = "\n".join(lines).strip()
    return text[:MAX_STEPS].rstrip()


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------------------
# Catalog operations
# ---------------------------------------------------------------------------
def find(skill_id: str) -> Optional[Tuple[str, Path, Dict[str, Any]]]:
    """Locate a skill by id across the catalogs, as ``(scope, path, skill)``."""
    for scope, path in catalogs():
        for skill in _parse(_read_text(path)):
            if skill["id"] == skill_id:
                return scope, path, skill
    return None


def active_skills() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for scope, path in catalogs():
        for skill in _parse(_read_text(path)):
            if skill["fields"].get("status") == STATUS_ACTIVE:
                out.append(skill)
    return out


def all_skills() -> List[Tuple[str, Dict[str, Any]]]:
    """Every skill across the catalogs as ``(scope, skill)``, drafts included.

    ``active_skills`` powers the always-loaded prompt index; this is the full
    picture for the ``list_all_skills`` meta tool, so a draft can still be
    found and read even before it is approved.
    """
    out: List[Tuple[str, Dict[str, Any]]] = []
    for scope, path in catalogs():
        for skill in _parse(_read_text(path)):
            out.append((scope, skill))
    return out


def draft_ids() -> List[str]:
    out: List[str] = []
    for _scope, path in catalogs():
        for skill in _parse(_read_text(path)):
            if skill["fields"].get("status") != STATUS_ACTIVE:
                out.append(skill["id"])
    return out


def prompt_block() -> str:
    """Always-loaded index: ids plus the "use when" line, nothing more."""
    active = active_skills()
    drafts = [sid for sid in draft_ids() if sid not in {s["id"] for s in active}]
    if not active and not drafts:
        return ""

    lines = [
        "",
        "## Skills you already know (procedural memory)",
        "These are reviewed, repeatable procedures. When a task matches one, call "
        "`skill_read` to load the full recipe before you start -- do not re-derive it. "
        "When you work out a new procedure (3+ steps, or something you would otherwise "
        "re-derive), call `skill_add`; it is saved as a draft and is only offered again "
        "once it is approved.",
    ]
    lines += [
        f"- **{skill['id']}** - use when: {skill['fields'].get('use when', '')}"
        for skill in active
    ]
    if drafts:
        lines += [
            "",
            "Drafts awaiting review (not reusable until approved): "
            + ", ".join(f"`{sid}`" for sid in drafts),
        ]
    return "\n".join(lines) + "\n"


def _log(event: Dict[str, Any]) -> None:
    line = (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(HISTORY, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line)          # single small write; O_APPEND keeps it atomic
    finally:
        os.close(fd)


def recent_outcomes(skill_id: str, limit: int = 3) -> List[str]:
    try:
        lines = HISTORY.read_text().splitlines()[-2000:]
    except (OSError, UnicodeDecodeError):
        return []
    outcomes: List[str] = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("event") == "skill_used" and entry.get("name") == skill_id:
            outcomes.append(str(entry.get("outcome", "")))
    return outcomes[-limit:]


def prepare_new_skill(skill_id: Any, use_when: Any, steps: Any,
                      scope: str = "global") -> Tuple[Optional[str], Optional[dict]]:
    """Validate a proposed draft without writing it.

    Returns ``(error, preview)``; ``preview`` holds the normalised values that
    ``add_skill`` would store. This lets a caller show the approval card before
    anything touches the catalog.
    """
    name = _clean_id(skill_id)
    trigger = _clean_use_when(use_when)
    body = _clean_steps(steps)
    if not name:
        return "name is required (short kebab-case, e.g. deploy-mac-mini)", None
    if not trigger:
        return "use_when is required: one line saying when to use the skill", None
    if not body:
        return "steps is required: numbered steps for the procedure", None

    existing = find(name)
    if existing:
        status = existing[2]["fields"].get("status", STATUS_DRAFT)
        return (
            f"skill '{name}' already exists ({status}). "
            f"Use skill_read to inspect it."
        ), None

    scope_name = (scope or "global").strip().lower()
    path = project_skills() if scope_name in {"project", "repo", "local"} else GLOBAL_SKILLS
    scope_name = "project" if path == project_skills() else "global"
    return None, {"name": name, "use_when": trigger, "steps": body, "scope": scope_name}


def add_skill(skill_id: Any, use_when: Any, steps: Any,
              scope: str = "global") -> Tuple[bool, str]:
    """Create a draft skill. Returns ``(ok, message)``."""
    error, preview = prepare_new_skill(skill_id, use_when, steps, scope)
    if error or preview is None:
        return False, error or "invalid skill"

    name = preview["name"]
    trigger = preview["use_when"]
    body = preview["steps"]
    scope_name = preview["scope"]
    path = project_skills() if scope_name == "project" else GLOBAL_SKILLS

    skill = {
        "id": name,
        "fields": {
            "use when": trigger,
            "status": STATUS_DRAFT,
            "scope": scope_name,
            "learned": _now(),
        },
        "steps": body,
    }
    with _file_lock():
        text = _read_text(path)
        skills = _parse(text)
        if any(item["id"] == name for item in skills):
            return False, f"skill '{name}' already exists ({scope_name})"
        skills.append(skill)
        _atomic_write(path, _compose(_preamble(text), skills))

    try:
        _log({"ts": time.time(), "event": "skill_added",
              "name": name, "scope": scope_name})
    except OSError:
        pass
    return True, (
        f"saved draft '{name}' ({scope_name}) to {path}. The save succeeded, but "
        "a draft is not offered in your skill index until it is promoted to "
        f"active (python skill_tools.py promote {name}); do not rely on it from "
        "memory in the meantime."
    )


def _mutate(skill_id: str, change) -> bool:
    """Apply ``change(skill)`` to one skill and rewrite its catalog."""
    found = find(skill_id)
    if not found:
        return False
    _scope, path, _skill = found
    with _file_lock():
        text = _read_text(path)
        skills = _parse(text)
        hit = False
        for skill in skills:
            if skill["id"] == skill_id:
                change(skill)
                hit = True
        if hit:
            _atomic_write(path, _compose(_preamble(text), skills))
    return hit


def promote(skill_id: str, evidence: str = "") -> bool:
    """draft -> active, recording what verified it."""
    name = _clean_id(skill_id)
    note = re.sub(r"\s+", " ", str(evidence or "")).strip()[:MAX_EVIDENCE]

    def change(skill: Dict[str, Any]) -> None:
        skill["fields"]["status"] = STATUS_ACTIVE
        skill["fields"]["verified"] = f"{_now()}" + (f" - {note}" if note else "")

    ok = _mutate(name, change)
    if ok:
        try:
            _log({"ts": time.time(), "event": "skill_promoted",
                  "name": name, "evidence": note})
        except OSError:
            pass
    return ok


def demote(skill_id: str) -> bool:
    def change(skill: Dict[str, Any]) -> None:
        skill["fields"]["status"] = STATUS_DRAFT
        skill["fields"].pop("verified", None)

    return _mutate(_clean_id(skill_id), change)


def remove(skill_id: str) -> bool:
    """Delete a skill block entirely."""
    name = _clean_id(skill_id)
    found = find(name)
    if not found:
        return False
    _scope, path, _skill = found
    with _file_lock():
        text = _read_text(path)
        kept = [skill for skill in _parse(text) if skill["id"] != name]
        _atomic_write(path, _compose(_preamble(text), kept))
    return True


def record_use(skill_id: str, outcome: str, evidence: str) -> Tuple[bool, str]:
    """Log an execution. ``evidence`` is what verified the result, not a claim."""
    name = _clean_id(skill_id)
    result = str(outcome or "").strip().lower()
    note = re.sub(r"\s+", " ", str(evidence or "")).strip()[:MAX_EVIDENCE]
    if not name:
        return False, "name is required"
    if result not in OUTCOMES:
        return False, "outcome must be one of: success, failed, partial"
    if not note:
        return False, (
            "evidence is required: say what proved it worked (command output, "
            "file, URL, test result), or how it failed"
        )

    found = find(name)
    if not found:
        return False, f"no skill named '{name}'; use skill_read to check the catalog"
    if found[2]["fields"].get("status") != STATUS_ACTIVE:
        return False, f"skill '{name}' is still a draft; it cannot be executed as trusted"

    stamp = f"{_now()} - {result}: {note}"

    def change(skill: Dict[str, Any]) -> None:
        skill["fields"]["last used"] = stamp[:MAX_EVIDENCE + 40]

    _mutate(name, change)
    try:
        _log({"ts": time.time(), "event": "skill_used",
              "name": name, "outcome": result, "evidence": note})
    except OSError as exc:
        return False, f"could not log usage: {exc}"

    message = f"logged {result} for '{name}'"
    recent = recent_outcomes(name)
    if len(recent) >= 3 and all(item == "failed" for item in recent):
        message += (
            ". The last 3 attempts failed: the recipe is probably stale. "
            "Say which step broke instead of following it again."
        )
    return True, message


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
class SkillReadTool(BaseTool):
    name = "skill_read"
    description = (
        "Read the full recipe for one skill from your catalog. Call this before "
        "executing a skill listed under 'Skills you already know' in your system "
        "prompt. Arguments: name (string, required) - the skill id."
    )
    parameters = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        raw = str(args.get("name", "")).strip()
        name = _clean_id(raw)
        if not name:
            return ToolResult.text("name is required", is_error=True)
        found = find(name)
        if not found:
            return ToolResult.text(
                f"No skill named '{name}'. It may not be recorded yet; "
                "use skill_add if you just worked out a procedure.",
                is_error=True,
            )
        scope, _path, skill = found
        status = skill["fields"].get("status", STATUS_DRAFT)
        header = f"## {skill['id']} ({status}, {scope})"
        if status != STATUS_ACTIVE:
            header += (
                "\nThis is a DRAFT awaiting review. Do not treat it as a proven "
                "recipe; if you need it now, verify each step as you go."
            )
        body = "\n".join(
            [f"**Use when:** {skill['fields'].get('use when', '')}",
             f"**Learned:** {skill['fields'].get('learned', '')}"]
            + ([f"**Verified:** {skill['fields']['verified']}"]
               if skill["fields"].get("verified") else [])
            + ([f"**Last used:** {skill['fields']['last used']}"]
               if skill["fields"].get("last used") else [])
            + ["", "**Steps:**", skill["steps"]]
        )
        return ToolResult.text(f"{header}\n\n{body}")


class SkillAddTool(BaseTool):
    name = "skill_add"
    description = (
        "Record a new repeatable procedure (a skill) as a DRAFT for review. Use "
        "this after you work out how to do something you would otherwise have to "
        "re-derive (3+ steps, or >30s of work). Not for facts or preferences "
        "(use memory_add / master_set) and not for one-off tasks. Arguments: "
        "name (kebab-case id), use_when (when to use it), steps (numbered steps), "
        "scope ('global' default, or 'project')."
    )
    parameters = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "use_when": {"type": "string"},
            "steps": {"type": "string"},
            "scope": {"type": "string", "default": "global"},
        },
        "required": ["name", "use_when", "steps"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        use_when = args.get("use_when", args.get("trigger", args.get("when")))
        scope = str(args.get("scope") or "global")

        # Validate first, so the user is never asked to approve something that
        # add_skill would reject anyway (missing fields, duplicate id).
        error, preview = prepare_new_skill(
            args.get("name"), use_when, args.get("steps"), scope
        )
        if error or preview is None:
            return ToolResult.text(error or "invalid skill", is_error=True)

        # Saving a draft changes Freeda's durable state, so ask first. The
        # workspace renders the card; a terminal gets a plain prompt; without
        # either, the request is denied rather than saved silently.
        decision = await asyncio.to_thread(
            approvals.request_approval,
            title="Freeda needs your approval",
            message=(
                "I worked out a repeatable procedure and want to save it as a "
                "skill. A draft stays out of my skill index until it is approved; "
                "choose 'Save & activate' to make it reusable right away."
            ),
            code=preview["steps"],
            meta=[
                {"label": "Skill", "value": preview["name"], "icon": "sparkles"},
                {"label": "Use when", "value": preview["use_when"], "icon": "compass"},
                {"label": "Scope", "value": preview["scope"], "icon": "folder"},
                {"label": "Status", "value": "draft — review before reuse",
                 "icon": "file-clock"},
            ],
            question="Do you want me to save this skill?",
            approve_label="Save draft",
            deny_label="Discard",
            kind="skill_draft",
            options=[{"id": "active", "label": "Save & activate"}],
        )
        if not decision.approved:
            return ToolResult.text(
                f"skill '{preview['name']}' was not saved: {decision.reason}."
            )

        ok, message = add_skill(
            args.get("name"), use_when, args.get("steps"), scope=scope,
        )
        if ok and decision.option == "active":
            name = preview["name"]
            if promote(name, evidence="approved with 'Save & activate'"):
                message += (
                    f" Promoted '{name}' to active, so it is offered in your skill "
                    "index from now on."
                )
            else:
                message += (
                    f" It was saved as a draft but could not be promoted; promote it "
                    f"with `python skill_tools.py promote {name}`."
                )
        return ToolResult.text(message, is_error=not ok)


class SkillUsedTool(BaseTool):
    name = "skill_used"
    description = (
        "Log the outcome of executing a skill, with the evidence that verified it. "
        "Call this immediately after finishing a skill. Failures are useful: they "
        "flag stale recipes. Arguments: name (string), outcome ('success', "
        "'failed' or 'partial'), evidence (string: what proved it worked, or how "
        "it failed)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "outcome": {"type": "string", "enum": list(OUTCOMES)},
            "evidence": {"type": "string"},
        },
        "required": ["name", "outcome", "evidence"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        ok, message = record_use(
            str(args.get("name", "")),
            str(args.get("outcome", "")),
            str(args.get("evidence", "")),
        )
        return ToolResult.text(message, is_error=not ok)


# ---------------------------------------------------------------------------
# Human review CLI
# ---------------------------------------------------------------------------
def _print_list(show_all: bool) -> None:
    rows = []
    for scope, path in catalogs():
        for skill in _parse(_read_text(path)):
            status = skill["fields"].get("status", STATUS_DRAFT)
            if not show_all and status != STATUS_ACTIVE:
                continue
            rows.append((skill["id"], status, scope,
                         skill["fields"].get("use when", "")))
    if not rows:
        print("no skills" + ("" if show_all else " (try --all to include drafts)"))
        return
    for name, status, scope, use_when in rows:
        print(f"{status:<7} {scope:<8} {name:<28} {use_when}")


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="skill_tools", description="Review Freeda's procedural memory."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    listing = sub.add_parser("list", help="list active skills")
    listing.add_argument("--all", action="store_true", help="include drafts")

    show = sub.add_parser("show", help="print one skill")
    show.add_argument("id")

    promote_p = sub.add_parser("promote", help="draft -> active (reusable)")
    promote_p.add_argument("id")
    promote_p.add_argument("--evidence", default="", help="what verified it")

    demote_p = sub.add_parser("demote", help="active -> draft")
    demote_p.add_argument("id")

    remove_p = sub.add_parser("remove", help="delete a skill")
    remove_p.add_argument("id")

    hist = sub.add_parser("history", help="recent executions")
    hist.add_argument("id", nargs="?")

    args = parser.parse_args(argv)

    if args.command == "list":
        _print_list(args.all)
        return 0
    if args.command == "show":
        found = find(_clean_id(args.id))
        if not found:
            print(f"no skill named '{args.id}'")
            return 1
        _scope, _path, skill = found
        print(_render(skill))
        return 0
    if args.command == "promote":
        if not promote(args.id, args.evidence):
            print(f"no skill named '{args.id}'")
            return 1
        print(f"promoted '{_clean_id(args.id)}' to active")
        return 0
    if args.command == "demote":
        if not demote(args.id):
            print(f"no skill named '{args.id}'")
            return 1
        print(f"demoted '{_clean_id(args.id)}' to draft")
        return 0
    if args.command == "remove":
        if not remove(args.id):
            print(f"no skill named '{args.id}'")
            return 1
        print(f"removed '{_clean_id(args.id)}'")
        return 0
    if args.command == "history":
        try:
            lines = HISTORY.read_text().splitlines()
        except (OSError, UnicodeDecodeError):
            lines = []
        wanted = _clean_id(args.id) if args.id else ""
        for line in lines[-100:]:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if wanted and entry.get("name") != wanted:
                continue
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.get("ts", 0)))
            print(f"{stamp}  {entry.get('event', ''):<14} "
                  f"{entry.get('name', ''):<28} "
                  f"{entry.get('outcome', '')} {entry.get('evidence', '')}".rstrip())
        return 0
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())